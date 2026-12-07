"""Catalogue use cases: categories, attributes, products, variants, barcodes, photos (INV-01/02/05, SET-02)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.modules.catalogue.domain import attributes as attr_rules
from app.modules.catalogue.domain.barcodes import CODE128, guess_type, validate_barcode
from app.modules.catalogue.domain.item_code import CodeContext, CodeFormat, SegmentCodeGenerator
from app.modules.catalogue.domain.tax import TaxSlab, parse_slabs, validate_rate
from app.modules.catalogue.infrastructure.images import process_photo
from app.modules.catalogue.infrastructure.models import (
    AttributeDefinition,
    Barcode,
    Category,
    CodeSequence,
    PriceRule,
    Product,
    ProductImage,
    ProductVariant,
)
from app.modules.settings.application.profile_query import active_profile
from app.modules.users.application import audit
from app.shared.kernel.actor import Actor, Perm
from app.shared.kernel.errors import Conflict, DomainError, Forbidden, NotFound
from app.shared.kernel.ids import new_id, utcnow
from app.shared.kernel.money import money
from app.shared.storage import get_storage

MAX_PHOTOS = 8
ANGLES = {"front", "back", "side", "detail", "label", "other"}
PRODUCT_FIELDS = ["name", "brand", "description", "hsn", "gst_rate", "attributes", "supplier_id", "is_active"]
PRICE_FIELDS = ("cost_price", "selling_price", "mrp")


@dataclass(frozen=True)
class VariantInfo:
    """What other modules (POS, inventory, offers) need to know about a sellable variant."""

    variant_id: uuid.UUID
    product_id: uuid.UUID
    item_code: str
    name: str
    brand: str | None
    category_id: uuid.UUID
    department_id: uuid.UUID
    category_path: tuple[uuid.UUID, ...]
    hsn: str
    gst_rate: Decimal
    slabs: tuple[TaxSlab, ...]
    selling_price: Decimal
    mrp: Decimal
    cost_price: Decimal
    unit: str
    variant_attributes: dict[str, Any]
    is_active: bool


class DbSequences:
    """SequenceSource backed by catalogue.code_sequence with an atomic upsert (numbers never reused)."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def next_value(self, key: str) -> int:
        stmt = (
            insert(CodeSequence)
            .values(key=key, last_value=1)
            .on_conflict_do_update(index_elements=[CodeSequence.key], set_={"last_value": CodeSequence.last_value + 1})
            .returning(CodeSequence.last_value)
        )
        return int(self.session.execute(stmt).scalar_one())


# ---------- categories ----------


def get_category(session: Session, category_id: uuid.UUID) -> Category:
    cat = session.get(Category, category_id)
    if cat is None:
        raise NotFound("Category not found", code="CATEGORY_NOT_FOUND")
    return cat


def category_chain(session: Session, category_id: uuid.UUID) -> list[Category]:
    """[category, parent, ..., department]."""
    chain: list[Category] = []
    current: Category | None = get_category(session, category_id)
    while current is not None:
        chain.append(current)
        current = session.get(Category, current.parent_id) if current.parent_id else None
        if len(chain) > 20:
            raise DomainError("Category tree is too deep or has a loop", code="CATEGORY_LOOP")
    return chain


def list_categories(session: Session) -> list[Category]:
    return list(session.scalars(select(Category).order_by(Category.level, Category.name)))


def create_category(session: Session, actor: Actor | None, data: dict[str, Any]) -> Category:
    parent = get_category(session, data["parent_id"]) if data.get("parent_id") else None
    code = data["code"].upper()
    if not code.isalnum():
        raise DomainError("Category code must be letters and digits", code="INVALID_CATEGORY_CODE")
    if data.get("gst_rate_default") is not None:
        validate_rate(Decimal(str(data["gst_rate_default"])))
    cat = Category(
        parent_id=parent.id if parent else None,
        code=code,
        name=data["name"],
        level=(parent.level + 1) if parent else 0,
        hsn_default=data.get("hsn_default"),
        gst_rate_default=data.get("gst_rate_default"),
        size_chart=data.get("size_chart"),
        created_by=actor.user_id if actor else None,
    )
    session.add(cat)
    session.flush()
    audit.record(session, actor, "create", "category", cat.id, after={"code": code, "name": cat.name})
    return cat


# ---------- attributes ----------


def create_attribute(session: Session, actor: Actor | None, data: dict[str, Any]) -> AttributeDefinition:
    if data["data_type"] not in attr_rules.DATA_TYPES:
        raise DomainError("Unknown attribute type", code="INVALID_ATTRIBUTE_TYPE")
    if data.get("category_id"):
        get_category(session, data["category_id"])
    ad = AttributeDefinition(
        category_id=data.get("category_id"),
        name=data["name"].lower(),
        label=data.get("label") or data["name"],
        data_type=data["data_type"],
        options=data.get("options") or [],
        is_required=data.get("is_required", False),
        is_variant=data.get("is_variant", False),
        sort_order=data.get("sort_order", 0),
        created_by=actor.user_id if actor else None,
    )
    session.add(ad)
    session.flush()
    audit.record(session, actor, "create", "attribute_definition", ad.id, after={"name": ad.name})
    return ad


def list_attributes(session: Session, category_id: uuid.UUID | None = None) -> list[AttributeDefinition]:
    stmt = select(AttributeDefinition).order_by(AttributeDefinition.sort_order, AttributeDefinition.name)
    if category_id:
        stmt = stmt.where(AttributeDefinition.category_id == category_id)
    return list(session.scalars(stmt))


def effective_attributes(session: Session, category_id: uuid.UUID) -> list[attr_rules.AttributeSpec]:
    """Attributes on the category and its ancestors; the closest definition of a name wins."""
    chain_ids = [c.id for c in category_chain(session, category_id)]
    defs = list(
        session.scalars(
            select(AttributeDefinition).where(
                or_(AttributeDefinition.category_id.in_(chain_ids), AttributeDefinition.category_id.is_(None))
            )
        )
    )
    rank = {cid: i for i, cid in enumerate(chain_ids)}
    defs.sort(key=lambda d: rank.get(d.category_id, len(chain_ids)) if d.category_id else len(chain_ids) + 1)
    seen: dict[str, attr_rules.AttributeSpec] = {}
    order: dict[str, int] = {}
    for d in defs:
        if d.name not in seen:
            seen[d.name] = attr_rules.AttributeSpec(
                d.name, d.label, d.data_type, d.is_required, d.is_variant, attr_rules.parse_options(d.options)
            )
            order[d.name] = d.sort_order
    return sorted(seen.values(), key=lambda s: (order[s.name], s.name))


def slabs_for(session: Session, category_path: Sequence[uuid.UUID]) -> tuple[TaxSlab, ...]:
    rules = session.scalars(
        select(PriceRule).where(
            PriceRule.is_active.is_(True),
            or_(PriceRule.category_id.in_(list(category_path)), PriceRule.category_id.is_(None)),
        )
    ).all()
    if not rules:
        return ()
    rank = {cid: i for i, cid in enumerate(category_path)}
    best = min(rules, key=lambda r: rank.get(r.category_id, len(category_path)) if r.category_id else 99)
    return parse_slabs(best.slabs)


# ---------- products ----------


def _generator(session: Session) -> SegmentCodeGenerator:
    return SegmentCodeGenerator(CodeFormat.from_dict(active_profile(session).code_format))


def _code_context(
    session: Session,
    product: Product,
    variant_attrs: dict[str, Any],
    specs: Sequence[attr_rules.AttributeSpec],
) -> CodeContext:
    category = get_category(session, product.category_id)
    department = get_category(session, product.department_id)
    by_name = {s.name: s for s in specs}
    attr_codes = {
        k: by_name[k].option_code(str(v)) if k in by_name else str(v)
        for k, v in {**product.attributes, **variant_attrs}.items()
    }
    return CodeContext(
        department.code,
        category.code if category.id != department.id else "",
        year=utcnow().year,
        attributes=attr_codes,
    )


def get_product(session: Session, product_id: uuid.UUID) -> Product:
    product = session.get(Product, product_id)
    if product is None:
        raise NotFound("Product not found", code="PRODUCT_NOT_FOUND")
    return product


def create_product(session: Session, actor: Actor, data: dict[str, Any]) -> Product:
    chain = category_chain(session, data["category_id"])
    category, department = chain[0], chain[-1]
    profile = active_profile(session)
    specs = effective_attributes(session, category.id)
    attributes = attr_rules.validate_values(specs, data.get("attributes") or {}, variant=False)
    hsn = data.get("hsn") or next((c.hsn_default for c in chain if c.hsn_default), None)
    if not hsn:
        raise DomainError("HSN code is required for GST invoices", code="HSN_REQUIRED", field="hsn")
    gst_rate = (
        Decimal(str(data["gst_rate"]))
        if data.get("gst_rate") is not None
        else next((c.gst_rate_default for c in chain if c.gst_rate_default is not None), profile.default_gst_rate)
    )
    validate_rate(gst_rate)
    unit = data.get("unit") or (profile.units[0] if profile.units else "PCS")
    if unit not in profile.units:
        raise DomainError(f"Unit must be one of {', '.join(profile.units)}", code="INVALID_UNIT")
    product = Product(
        id=new_id(),
        category_id=category.id,
        department_id=department.id,
        name=data["name"],
        brand=data.get("brand"),
        description=data.get("description"),
        hsn=hsn,
        gst_rate=gst_rate,
        attributes=attributes,
        tags=data.get("tags") or [],
        supplier_id=data.get("supplier_id"),
        unit=unit,
        created_by=actor.user_id,
        style_code="",
    )
    product.variants = []
    product.images = []
    gen = _generator(session)
    product.style_code = gen.new_style_code(_code_context(session, product, {}, specs), DbSequences(session))
    session.add(product)
    session.flush()
    audit.record(
        session,
        actor,
        "create",
        "product",
        product.id,
        after={"style_code": product.style_code, **audit.snapshot(product, PRODUCT_FIELDS)},
    )
    if data.get("variants"):
        generate_variants(session, actor, product.id, data["variants"])
    return product


def update_product(session: Session, actor: Actor, product: Product, data: dict[str, Any]) -> Product:
    before = audit.snapshot(product, PRODUCT_FIELDS)
    if "is_active" in data and not data["is_active"] and not actor.has(Perm.CATALOGUE_DELETE):
        raise Forbidden("Only an admin can remove products", code="FORBIDDEN")
    if "attributes" in data:
        specs = effective_attributes(session, product.category_id)
        data["attributes"] = attr_rules.validate_values(specs, data["attributes"] or {}, variant=False)
    if "gst_rate" in data and data["gst_rate"] is not None:
        validate_rate(Decimal(str(data["gst_rate"])))
    for field in (
        "name",
        "brand",
        "description",
        "hsn",
        "gst_rate",
        "attributes",
        "tags",
        "supplier_id",
        "is_active",
    ):
        if field in data and data[field] is not None:
            setattr(product, field, data[field])
    product.updated_by = actor.user_id
    session.flush()
    audit.record(
        session,
        actor,
        "update",
        "product",
        product.id,
        before=before,
        after=audit.snapshot(product, PRODUCT_FIELDS),
    )
    return product


def record_ai_suggestion(session: Session, product: Product, suggestion: dict[str, Any]) -> None:
    product.ai_description = suggestion


def search_products(
    session: Session,
    q: str | None,
    category_id: uuid.UUID | None,
    include_inactive: bool,
    after_id: uuid.UUID | None,
    limit: int,
) -> list[Product]:
    stmt = select(Product)
    if not include_inactive:
        stmt = stmt.where(Product.is_active.is_(True))
    if category_id:
        stmt = stmt.where(or_(Product.category_id == category_id, Product.department_id == category_id))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Product.name.ilike(like), Product.style_code.ilike(like), Product.brand.ilike(like)))
    if after_id:
        stmt = stmt.where(Product.id < after_id)
    return list(session.scalars(stmt.order_by(Product.id.desc()).limit(limit)))


# ---------- variants and barcodes ----------


def generate_variants(
    session: Session, actor: Actor, product_id: uuid.UUID, data: dict[str, Any]
) -> list[ProductVariant]:
    """Create every combination of the chosen variant values (INV-02). Existing combinations are skipped."""
    product = get_product(session, product_id)
    specs = effective_attributes(session, product.category_id)
    combos = attr_rules.variant_combinations(specs, data.get("values") or {})
    cost, price = money(data["cost_price"]), money(data["selling_price"])
    mrp = money(data.get("mrp") or data["selling_price"])
    if price > mrp:
        raise DomainError("Selling price can't be above MRP", code="PRICE_ABOVE_MRP")
    existing = {tuple(sorted(v.variant_attributes.items())) for v in product.variants}
    gen = _generator(session)
    created = []
    for combo in combos:
        if tuple(sorted(combo.items())) in existing:
            continue
        code = gen.item_code(product.style_code, _code_context(session, product, combo, specs))
        variant = ProductVariant(
            product_id=product.id,
            item_code=code,
            variant_attributes=combo,
            cost_price=cost,
            selling_price=price,
            mrp=mrp,
            reorder_level=Decimal(str(data.get("reorder_level") or 0)),
            created_by=actor.user_id,
        )
        variant.barcodes = [Barcode(value=code, type=CODE128, is_primary=True)]
        session.add(variant)
        created.append(variant)
    session.flush()
    session.refresh(product)
    for v in created:
        audit.record(
            session,
            actor,
            "create",
            "product_variant",
            v.id,
            after={"item_code": v.item_code, "selling_price": v.selling_price, "mrp": v.mrp},
        )
    return created


def get_variant(session: Session, variant_id: uuid.UUID) -> ProductVariant:
    variant = session.get(ProductVariant, variant_id)
    if variant is None:
        raise NotFound("Item not found", code="ITEM_NOT_FOUND")
    return variant


def update_variant(session: Session, actor: Actor, variant_id: uuid.UUID, data: dict[str, Any]) -> ProductVariant:
    variant = get_variant(session, variant_id)
    changes_price = any(data.get(f) is not None for f in PRICE_FIELDS)
    if changes_price and not actor.has(Perm.CATALOGUE_PRICE):
        raise Forbidden("Only an admin can change prices", code="FORBIDDEN")
    if data.get("is_active") is False and not actor.has(Perm.CATALOGUE_DELETE):
        raise Forbidden("Only an admin can remove items", code="FORBIDDEN")
    before = {f: getattr(variant, f) for f in (*PRICE_FIELDS, "reorder_level", "is_active")}
    for f in PRICE_FIELDS:
        if data.get(f) is not None:
            setattr(variant, f, money(data[f]))
    if data.get("reorder_level") is not None:
        variant.reorder_level = Decimal(str(data["reorder_level"]))
    if data.get("is_active") is not None:
        variant.is_active = data["is_active"]
    if variant.selling_price > variant.mrp:
        raise DomainError("Selling price can't be above MRP", code="PRICE_ABOVE_MRP")
    variant.updated_by = actor.user_id
    session.flush()
    audit.record(
        session,
        actor,
        "update",
        "product_variant",
        variant.id,
        before=before,
        after={f: getattr(variant, f) for f in before},
    )
    return variant


def add_barcode(session: Session, actor: Actor, variant_id: uuid.UUID, value: str, kind: str | None) -> Barcode:
    variant = get_variant(session, variant_id)
    kind = kind or guess_type(value)
    value = validate_barcode(value, kind)
    if session.scalar(select(Barcode).where(Barcode.value == value)):
        raise Conflict("This barcode is already used by another item", code="BARCODE_TAKEN")
    bc = Barcode(variant_id=variant.id, value=value, type=kind, is_primary=False)
    session.add(bc)
    session.flush()
    audit.record(session, actor, "create", "barcode", bc.id, after={"value": value, "variant": variant.item_code})
    return bc


def find_by_barcode(session: Session, value: str) -> ProductVariant | None:
    """Fast path for scanning: one indexed lookup on barcode.value, then item_code as fallback."""
    value = value.strip()
    variant_id = session.scalar(select(Barcode.variant_id).where(Barcode.value == value))
    if variant_id:
        return session.get(ProductVariant, variant_id)
    return session.scalar(select(ProductVariant).where(func.upper(ProductVariant.item_code) == value.upper()))


def search_items(session: Session, q: str, limit: int = 20) -> list[ProductVariant]:
    """Search by code, name, brand or attribute value when the barcode is missing (POS-02)."""
    like = f"%{q.strip()}%"
    stmt = (
        select(ProductVariant)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(ProductVariant.is_active.is_(True), Product.is_active.is_(True))
        .where(
            or_(
                ProductVariant.item_code.ilike(like),
                Product.name.ilike(like),
                Product.brand.ilike(like),
                func.cast(ProductVariant.variant_attributes, type_=Product.name.type).ilike(like),
                func.cast(Product.attributes, type_=Product.name.type).ilike(like),
            )
        )
        .order_by(Product.name, ProductVariant.item_code)
        .limit(limit)
    )
    return list(session.scalars(stmt))


def active_variants(
    session: Session,
    *,
    variant_id: uuid.UUID | None = None,
    reorder_only: bool = False,
    limit: int | None = None,
) -> list[ProductVariant]:
    """Public query for other modules (inventory stock lists): active variants ordered by item code."""
    stmt = select(ProductVariant).where(ProductVariant.is_active.is_(True))
    if variant_id:
        stmt = stmt.where(ProductVariant.id == variant_id)
    if reorder_only:
        stmt = stmt.where(ProductVariant.reorder_level > 0)
    stmt = stmt.order_by(ProductVariant.item_code)
    return list(session.scalars(stmt.limit(limit) if limit else stmt))


def variants_in_scope(session: Session, kind: str, ids: list[uuid.UUID]) -> list[ProductVariant]:
    """Active variants in all products, some departments, or some categories (with sub-categories)."""
    stmt = (
        select(ProductVariant)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(ProductVariant.is_active.is_(True))
    )
    if kind == "department":
        stmt = stmt.where(Product.department_id.in_(ids))
    elif kind == "category":
        all_ids = set(ids)
        for cat in list_categories(session):
            if any(c.id in ids for c in category_chain(session, cat.id)):
                all_ids.add(cat.id)
        stmt = stmt.where(Product.category_id.in_(all_ids))
    return list(session.scalars(stmt))


def item_labels(session: Session, variant_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, tuple[str, str]]:
    """Item code and product name for a batch of variants, for lists shown to people."""
    if not variant_ids:
        return {}
    rows = session.execute(
        select(ProductVariant.id, ProductVariant.item_code, Product.name)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(ProductVariant.id.in_(list(variant_ids)))
    ).all()
    return {r[0]: (r[1], r[2]) for r in rows}


def variant_info(session: Session, variant_id: uuid.UUID) -> VariantInfo:
    v = get_variant(session, variant_id)
    p = v.product
    path = tuple(c.id for c in category_chain(session, p.category_id))
    return VariantInfo(
        variant_id=v.id,
        product_id=p.id,
        item_code=v.item_code,
        name=p.name,
        brand=p.brand,
        category_id=p.category_id,
        department_id=p.department_id,
        category_path=path,
        hsn=p.hsn,
        gst_rate=Decimal(p.gst_rate),
        slabs=slabs_for(session, path),
        selling_price=Decimal(v.selling_price),
        mrp=Decimal(v.mrp),
        cost_price=Decimal(v.cost_price),
        unit=p.unit,
        variant_attributes=dict(v.variant_attributes),
        is_active=v.is_active and p.is_active,
    )


# ---------- photos ----------


def add_photo(session: Session, actor: Actor, product_id: uuid.UUID, data: bytes, angle: str) -> ProductImage:
    product = get_product(session, product_id)
    if len(product.images) >= MAX_PHOTOS:
        raise DomainError(f"A product can have at most {MAX_PHOTOS} photos", code="TOO_MANY_PHOTOS")
    if angle not in ANGLES:
        raise DomainError(f"Angle must be one of {', '.join(sorted(ANGLES))}", code="INVALID_ANGLE")
    main, thumb = process_photo(data)
    image_id = new_id()
    key = f"products/{product.id}/{image_id}.jpg"
    thumb_key = f"products/{product.id}/{image_id}_thumb.jpg"
    storage = get_storage()
    storage.save(key, main)
    storage.save(thumb_key, thumb)
    img = ProductImage(
        id=image_id,
        product_id=product.id,
        file_key=key,
        thumbnail_key=thumb_key,
        angle=angle,
        sort_order=len(product.images),
        is_main=not product.images,
        created_by=actor.user_id,
    )
    session.add(img)
    session.flush()
    session.refresh(product)
    audit.record(session, actor, "create", "product_image", img.id, after={"product": product.style_code})
    return img


def arrange_photos(
    session: Session, actor: Actor, product_id: uuid.UUID, order: list[uuid.UUID], main_id: uuid.UUID | None
) -> Product:
    product = get_product(session, product_id)
    by_id = {i.id: i for i in product.images}
    if set(order) != set(by_id):
        raise DomainError("Send every photo id exactly once", code="INVALID_PHOTO_ORDER")
    for pos, image_id in enumerate(order):
        by_id[image_id].sort_order = pos
    if main_id is not None:
        if main_id not in by_id:
            raise NotFound("Photo not found", code="PHOTO_NOT_FOUND")
        session.execute(update(ProductImage).where(ProductImage.product_id == product.id).values(is_main=False))
        session.flush()
        by_id[main_id].is_main = True
    session.flush()
    session.refresh(product)
    audit.record(
        session,
        actor,
        "update",
        "product_image_order",
        product.id,
        after={"order": [str(i) for i in order], "main": str(main_id) if main_id else None},
    )
    return product


def delete_photo(session: Session, actor: Actor, product_id: uuid.UUID, image_id: uuid.UUID) -> None:
    product = get_product(session, product_id)
    img = next((i for i in product.images if i.id == image_id), None)
    if img is None:
        raise NotFound("Photo not found", code="PHOTO_NOT_FOUND")
    was_main = img.is_main
    product.images.remove(img)
    session.flush()
    if was_main and product.images:
        product.images[0].is_main = True
    get_storage().delete(img.file_key)
    get_storage().delete(img.thumbnail_key)
    audit.record(session, actor, "delete", "product_image", image_id, before={"product": product.style_code})


def photo_bytes(session: Session, product_id: uuid.UUID) -> list[bytes]:
    product = get_product(session, product_id)
    storage = get_storage()
    return [storage.load(i.file_key) for i in product.images]


# ---------- business profile catalogue import/export ----------


def _resolve_options(spec: Any, template: dict[str, Any], size_chart: str | None) -> list[Any]:
    if isinstance(spec, list):
        return spec
    if spec == "@colours":
        return list(template.get("colours", []))
    if isinstance(spec, str) and spec.startswith("@size_chart:"):
        chart = size_chart or spec.split(":", 1)[1]
        return list(template.get("size_charts", {}).get(chart, []))
    return []


def import_catalogue(session: Session, actor: Actor | None, template: dict[str, Any]) -> int:
    """Create the catalogue tree, attribute definitions and GST price rules from a profile file."""
    existing = {(c.parent_id, c.code): c for c in session.scalars(select(Category))}
    created = 0
    common = template.get("common_attributes", [])

    def ensure_attrs(node: dict[str, Any], cat: Category, is_department: bool) -> None:
        chart = node.get("size_chart")
        if node.get("attributes"):  # a previously exported profile carries explicit definitions
            specs = node["attributes"]
        elif is_department:
            specs = [{**a, "options": _resolve_options(a.get("options"), template, chart)} for a in common]
        elif chart:  # a child with its own size chart overrides only the size attribute
            specs = [
                {**a, "options": _resolve_options(a.get("options"), template, chart)}
                for a in common
                if a["data_type"] == "size"
            ]
        else:
            return
        have = {
            a.name
            for a in session.scalars(select(AttributeDefinition).where(AttributeDefinition.category_id == cat.id))
        }
        for i, a in enumerate(specs):
            if a["name"] not in have:
                create_attribute(session, actor, {**a, "category_id": cat.id, "sort_order": i})

    def walk(nodes: list[dict[str, Any]], parent: Category | None) -> None:
        nonlocal created
        for node in nodes:
            key = (parent.id if parent else None, node["code"].upper())
            cat = existing.get(key)
            if cat is None:
                cat = create_category(
                    session,
                    actor,
                    {
                        "parent_id": parent.id if parent else None,
                        "code": node["code"],
                        "name": node["name"],
                        "hsn_default": node.get("hsn"),
                        "gst_rate_default": node.get("gst_rate"),
                        "size_chart": node.get("size_chart"),
                    },
                )
                existing[key] = cat
                created += 1
            ensure_attrs(node, cat, parent is None)
            walk(node.get("children", []), cat)

    walk(template.get("catalogue", []), None)
    for rule in template.get("tax_regime", {}).get("price_rules", []):
        parse_slabs(rule["slabs"])
        if not session.scalar(select(PriceRule).where(PriceRule.name == rule["name"])):
            session.add(PriceRule(name=rule["name"], category_id=None, slabs=rule["slabs"]))
    session.flush()
    return created


def export_catalogue(session: Session) -> dict[str, Any]:
    cats = list_categories(session)
    attrs = list(session.scalars(select(AttributeDefinition)))
    by_parent: dict[uuid.UUID | None, list[Category]] = {}
    for c in cats:
        by_parent.setdefault(c.parent_id, []).append(c)

    def node(c: Category) -> dict[str, Any]:
        out: dict[str, Any] = {"code": c.code, "name": c.name}
        if c.hsn_default:
            out["hsn"] = c.hsn_default
        if c.gst_rate_default is not None:
            out["gst_rate"] = str(c.gst_rate_default)
        if c.size_chart:
            out["size_chart"] = c.size_chart
        out["children"] = [node(ch) for ch in by_parent.get(c.id, [])]
        out["attributes"] = [
            {
                "name": a.name,
                "label": a.label,
                "data_type": a.data_type,
                "options": a.options,
                "is_required": a.is_required,
                "is_variant": a.is_variant,
            }
            for a in attrs
            if a.category_id == c.id
        ]
        return out

    return {"catalogue": [node(c) for c in by_parent.get(None, [])]}
