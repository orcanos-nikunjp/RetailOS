from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Header, Response, UploadFile
from pydantic import Field
from sqlalchemy.orm import Session

from app.modules.ai.application import services as ai
from app.modules.catalogue.application import services as svc
from app.modules.catalogue.domain.labels import LabelData, render_tspl
from app.modules.catalogue.infrastructure.models import Product, ProductVariant
from app.modules.inventory.application import services as inventory
from app.modules.settings.application.profile_query import get_store
from app.modules.users.api.deps import current_actor, require
from app.modules.users.application import audit
from app.shared.api.http import check_if_match, set_etag
from app.shared.api.schemas import ApiModel, MoneyStr, Page, QtyStr, clamp_limit, decode_cursor, encode_cursor
from app.shared.db.base import get_session
from app.shared.kernel.actor import Actor, Perm
from app.shared.kernel.errors import DomainError, NotFound
from app.shared.printing import PrinterError, get_printer_driver
from app.shared.storage import get_storage

router = APIRouter(tags=["catalogue"])


class CategoryIn(ApiModel):
    parent_id: uuid.UUID | None = None
    code: str = Field(min_length=1, max_length=10)
    name: str = Field(min_length=1, max_length=80)
    hsn_default: str | None = Field(default=None, max_length=8)
    gst_rate_default: Decimal | None = None
    size_chart: str | None = None


class CategoryOut(ApiModel):
    id: uuid.UUID
    parent_id: uuid.UUID | None
    code: str
    name: str
    level: int
    hsn_default: str | None
    gst_rate_default: Decimal | None
    size_chart: str | None


class AttributeIn(ApiModel):
    category_id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=40, pattern=r"^[a-z][a-z0-9_]*$")
    label: str | None = Field(default=None, max_length=80)
    data_type: str
    options: list[Any] = Field(default_factory=list)
    is_required: bool = False
    is_variant: bool = False
    sort_order: int = 0


class AttributeOut(ApiModel):
    id: uuid.UUID
    category_id: uuid.UUID | None
    name: str
    label: str
    data_type: str
    options: list[Any]
    is_required: bool
    is_variant: bool
    sort_order: int


class EffectiveAttribute(ApiModel):
    name: str
    label: str
    data_type: str
    is_required: bool
    is_variant: bool
    options: list[dict[str, str]]


class BarcodeOut(ApiModel):
    id: uuid.UUID
    value: str
    type: str
    is_primary: bool


class VariantOut(ApiModel):
    id: uuid.UUID
    item_code: str
    variant_attributes: dict[str, Any]
    cost_price: MoneyStr | None = None
    selling_price: MoneyStr
    mrp: MoneyStr
    reorder_level: QtyStr
    is_active: bool
    barcodes: list[BarcodeOut]
    on_hand: QtyStr | None = None


class ImageOut(ApiModel):
    id: uuid.UUID
    angle: str
    sort_order: int
    is_main: bool
    url: str
    thumbnail_url: str


class ProductOut(ApiModel):
    id: uuid.UUID
    category_id: uuid.UUID
    department_id: uuid.UUID
    style_code: str
    name: str
    brand: str | None
    description: str | None
    ai_description: dict[str, Any] | None
    hsn: str
    gst_rate: Decimal
    attributes: dict[str, Any]
    tags: list[Any]
    supplier_id: uuid.UUID | None
    unit: str
    is_active: bool
    version: int
    variants: list[VariantOut]
    images: list[ImageOut]


class ProductSummary(ApiModel):
    id: uuid.UUID
    style_code: str
    name: str
    brand: str | None
    category_id: uuid.UUID
    is_active: bool
    variant_count: int
    main_thumbnail_url: str | None


class VariantSpec(ApiModel):
    values: dict[str, list[str]]
    cost_price: Decimal = Field(ge=0)
    selling_price: Decimal = Field(gt=0)
    mrp: Decimal | None = Field(default=None, gt=0)
    reorder_level: Decimal | None = Field(default=None, ge=0)


class ProductIn(ApiModel):
    category_id: uuid.UUID
    name: str = Field(min_length=2, max_length=160)
    brand: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=2000)
    hsn: str | None = Field(default=None, pattern=r"^\d{4,8}$")
    gst_rate: Decimal | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    supplier_id: uuid.UUID | None = None
    unit: str | None = None
    variants: VariantSpec | None = None


class ProductPatch(ApiModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    brand: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=2000)
    hsn: str | None = Field(default=None, pattern=r"^\d{4,8}$")
    gst_rate: Decimal | None = None
    attributes: dict[str, Any] | None = None
    tags: list[str] | None = None
    supplier_id: uuid.UUID | None = None
    is_active: bool | None = None


class VariantPatch(ApiModel):
    cost_price: Decimal | None = Field(default=None, ge=0)
    selling_price: Decimal | None = Field(default=None, gt=0)
    mrp: Decimal | None = Field(default=None, gt=0)
    reorder_level: Decimal | None = Field(default=None, ge=0)
    is_active: bool | None = None


class BarcodeIn(ApiModel):
    value: str = Field(min_length=1, max_length=48)
    type: str | None = Field(default=None, pattern="^(CODE128|EAN13)$")


def _image_out(img: Any) -> ImageOut:
    return ImageOut(
        id=img.id,
        angle=img.angle,
        sort_order=img.sort_order,
        is_main=img.is_main,
        url=f"/api/v1/files/{img.file_key}",
        thumbnail_url=f"/api/v1/files/{img.thumbnail_key}",
    )


def variant_out(v: ProductVariant, actor: Actor, on_hand: Decimal | None = None) -> VariantOut:
    return VariantOut(
        id=v.id,
        item_code=v.item_code,
        variant_attributes=v.variant_attributes,
        cost_price=v.cost_price if actor.can_see_cost else None,
        selling_price=v.selling_price,
        mrp=v.mrp,
        reorder_level=v.reorder_level,
        is_active=v.is_active,
        barcodes=[BarcodeOut.model_validate(b) for b in v.barcodes],
        on_hand=on_hand,
    )


def product_out(session: Session, p: Product, actor: Actor) -> ProductOut:
    stock = inventory.on_hand(session, actor.store_id, [v.id for v in p.variants])
    return ProductOut(
        id=p.id,
        category_id=p.category_id,
        department_id=p.department_id,
        style_code=p.style_code,
        name=p.name,
        brand=p.brand,
        description=p.description,
        ai_description=p.ai_description,
        hsn=p.hsn,
        gst_rate=p.gst_rate,
        attributes=p.attributes,
        tags=p.tags,
        supplier_id=p.supplier_id,
        unit=p.unit,
        is_active=p.is_active,
        version=p.version,
        variants=[variant_out(v, actor, stock[v.id]) for v in p.variants],
        images=[_image_out(i) for i in p.images],
    )


# ---------- categories and attributes ----------


@router.get("/categories", response_model=list[CategoryOut])
def list_categories(
    _: Actor = Depends(current_actor), session: Session = Depends(get_session, scope="function")
) -> list[Any]:
    return svc.list_categories(session)


@router.post("/categories", response_model=CategoryOut, status_code=201)
def create_category(
    body: CategoryIn,
    actor: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    return svc.create_category(session, actor, body.model_dump())


@router.get("/attribute-definitions", response_model=list[AttributeOut])
def list_attributes(
    category_id: uuid.UUID | None = None,
    _: Actor = Depends(current_actor),
    session: Session = Depends(get_session, scope="function"),
) -> list[Any]:
    return svc.list_attributes(session, category_id)


@router.get("/categories/{category_id}/attributes", response_model=list[EffectiveAttribute])
def effective_attributes(
    category_id: uuid.UUID,
    _: Actor = Depends(current_actor),
    session: Session = Depends(get_session, scope="function"),
) -> list[EffectiveAttribute]:
    """Attributes for the dynamic product form, including those inherited from parent categories."""
    return [
        EffectiveAttribute(
            name=s.name,
            label=s.label,
            data_type=s.data_type,
            is_required=s.is_required,
            is_variant=s.is_variant,
            options=[{"code": o.code, "label": o.label} for o in s.options],
        )
        for s in svc.effective_attributes(session, category_id)
    ]


@router.post("/attribute-definitions", response_model=AttributeOut, status_code=201)
def create_attribute(
    body: AttributeIn,
    actor: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    return svc.create_attribute(session, actor, body.model_dump())


# ---------- products ----------


@router.get("/products", response_model=Page[ProductSummary])
def list_products(
    q: str | None = None,
    category_id: uuid.UUID | None = None,
    include_inactive: bool = False,
    limit: int = 50,
    cursor: str | None = None,
    _: Actor = Depends(current_actor),
    session: Session = Depends(get_session, scope="function"),
) -> Page[ProductSummary]:
    limit = clamp_limit(limit)
    rows = svc.search_products(session, q, category_id, include_inactive, decode_cursor(cursor), limit + 1)
    items = [
        ProductSummary(
            id=p.id,
            style_code=p.style_code,
            name=p.name,
            brand=p.brand,
            category_id=p.category_id,
            is_active=p.is_active,
            variant_count=len(p.variants),
            main_thumbnail_url=next((f"/api/v1/files/{i.thumbnail_key}" for i in p.images if i.is_main), None),
        )
        for p in rows[:limit]
    ]
    return Page[ProductSummary](
        items=items, next_cursor=encode_cursor(rows[limit - 1].id) if len(rows) > limit else None
    )


@router.post("/products", response_model=ProductOut, status_code=201)
def create_product(
    body: ProductIn,
    response: Response,
    actor: Actor = Depends(require(Perm.CATALOGUE_EDIT)),
    session: Session = Depends(get_session, scope="function"),
) -> ProductOut:
    data = body.model_dump()
    if body.variants:
        data["variants"] = body.variants.model_dump()
    product = svc.create_product(session, actor, data)
    session.refresh(product)
    set_etag(response, product.version)
    return product_out(session, product, actor)


@router.get("/products/{product_id}", response_model=ProductOut)
def get_product(
    product_id: uuid.UUID,
    response: Response,
    actor: Actor = Depends(current_actor),
    session: Session = Depends(get_session, scope="function"),
) -> ProductOut:
    product = svc.get_product(session, product_id)
    set_etag(response, product.version)
    return product_out(session, product, actor)


@router.patch("/products/{product_id}", response_model=ProductOut)
def update_product(
    product_id: uuid.UUID,
    body: ProductPatch,
    response: Response,
    if_match: str | None = Header(default=None),
    actor: Actor = Depends(require(Perm.CATALOGUE_EDIT)),
    session: Session = Depends(get_session, scope="function"),
) -> ProductOut:
    product = svc.get_product(session, product_id)
    check_if_match(if_match, product.version)
    product = svc.update_product(session, actor, product, body.model_dump(exclude_unset=True))
    session.refresh(product)
    set_etag(response, product.version)
    return product_out(session, product, actor)


@router.post("/products/{product_id}/variants:generate", response_model=list[VariantOut], status_code=201)
def generate_variants(
    product_id: uuid.UUID,
    body: VariantSpec,
    actor: Actor = Depends(require(Perm.CATALOGUE_EDIT)),
    session: Session = Depends(get_session, scope="function"),
) -> list[VariantOut]:
    return [variant_out(v, actor) for v in svc.generate_variants(session, actor, product_id, body.model_dump())]


@router.patch("/variants/{variant_id}", response_model=VariantOut)
def update_variant(
    variant_id: uuid.UUID,
    body: VariantPatch,
    actor: Actor = Depends(require(Perm.CATALOGUE_EDIT)),
    session: Session = Depends(get_session, scope="function"),
) -> VariantOut:
    return variant_out(svc.update_variant(session, actor, variant_id, body.model_dump(exclude_unset=True)), actor)


@router.post("/variants/{variant_id}/barcodes", response_model=BarcodeOut, status_code=201)
def add_barcode(
    variant_id: uuid.UUID,
    body: BarcodeIn,
    actor: Actor = Depends(require(Perm.CATALOGUE_EDIT)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    return svc.add_barcode(session, actor, variant_id, body.value, body.type)


# ---------- photos ----------


@router.post("/products/{product_id}/images", response_model=ImageOut, status_code=201)
def upload_image(
    product_id: uuid.UUID,
    file: UploadFile = File(...),
    angle: str = Form("front"),
    actor: Actor = Depends(require(Perm.CATALOGUE_EDIT)),
    session: Session = Depends(get_session, scope="function"),
) -> ImageOut:
    data = file.file.read(15 * 1024 * 1024 + 1)
    return _image_out(svc.add_photo(session, actor, product_id, data, angle))


class ArrangeIn(ApiModel):
    order: list[uuid.UUID]
    main_id: uuid.UUID | None = None


@router.put("/products/{product_id}/images", response_model=list[ImageOut])
def arrange_images(
    product_id: uuid.UUID,
    body: ArrangeIn,
    actor: Actor = Depends(require(Perm.CATALOGUE_EDIT)),
    session: Session = Depends(get_session, scope="function"),
) -> list[ImageOut]:
    product = svc.arrange_photos(session, actor, product_id, body.order, body.main_id)
    return [_image_out(i) for i in product.images]


@router.delete("/products/{product_id}/images/{image_id}", status_code=204)
def delete_image(
    product_id: uuid.UUID,
    image_id: uuid.UUID,
    actor: Actor = Depends(require(Perm.CATALOGUE_EDIT)),
    session: Session = Depends(get_session, scope="function"),
) -> Response:
    svc.delete_photo(session, actor, product_id, image_id)
    return Response(status_code=204)


@router.get(
    "/files/{key:path}",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {"schema": {"type": "string", "format": "binary"}}}}},
)
def get_file(key: str, _: Actor = Depends(current_actor)) -> Response:
    if not key.startswith(("products/", "store/")):
        raise NotFound("File not found", code="FILE_NOT_FOUND")
    try:
        data = get_storage().load(key)
    except (FileNotFoundError, ValueError) as exc:
        raise NotFound("File not found", code="FILE_NOT_FOUND") from exc
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


class AISuggestion(ApiModel):
    short_name: str
    description: str
    attributes: dict[str, str]
    tags: list[str]
    confidence: float


@router.post("/products/{product_id}/ai-description", response_model=AISuggestion)
def ai_description(
    product_id: uuid.UUID,
    actor: Actor = Depends(require(Perm.CATALOGUE_EDIT)),
    session: Session = Depends(get_session, scope="function"),
) -> AISuggestion:
    """Suggestions only: the form shows them as 'AI suggested' and the user edits before saving (INV-06)."""
    product = svc.get_product(session, product_id)
    dept = svc.get_category(session, product.department_id).name
    cat = svc.get_category(session, product.category_id).name
    data = ai.describe_product(session, actor, svc.photo_bytes(session, product_id), dept, cat)
    svc.record_ai_suggestion(session, product, data)
    return AISuggestion(**data)


# ---------- scanning, search and labels ----------


class LookupOut(ApiModel):
    variant: VariantOut
    product_id: uuid.UUID
    product_name: str
    style_code: str
    brand: str | None


@router.get("/lookup/barcode/{value}", response_model=LookupOut)
def lookup_barcode(
    value: str,
    actor: Actor = Depends(current_actor),
    session: Session = Depends(get_session, scope="function"),
) -> LookupOut:
    """Fast path used by every scan. 404 ITEM_NOT_FOUND tells the UI to open 'Add new product'."""
    variant = svc.find_by_barcode(session, value)
    if variant is None:
        raise NotFound("Unknown barcode", code="ITEM_NOT_FOUND", barcode=value)
    stock = inventory.on_hand(session, actor.store_id, [variant.id])[variant.id]
    return LookupOut(
        variant=variant_out(variant, actor, stock),
        product_id=variant.product.id,
        product_name=variant.product.name,
        style_code=variant.product.style_code,
        brand=variant.product.brand,
    )


@router.get("/search/items", response_model=list[LookupOut])
def search_items(
    q: str = "",
    limit: int = 20,
    actor: Actor = Depends(current_actor),
    session: Session = Depends(get_session, scope="function"),
) -> list[LookupOut]:
    if len(q.strip()) < 2:
        return []
    variants = svc.search_items(session, q, clamp_limit(limit))
    stock = inventory.on_hand(session, actor.store_id, [v.id for v in variants])
    return [
        LookupOut(
            variant=variant_out(v, actor, stock[v.id]),
            product_id=v.product.id,
            product_name=v.product.name,
            style_code=v.product.style_code,
            brand=v.product.brand,
        )
        for v in variants
    ]


class LabelItem(ApiModel):
    variant_id: uuid.UUID
    quantity: int = Field(ge=1, le=500)


class LabelsIn(ApiModel):
    items: list[LabelItem] = Field(min_length=1, max_length=500)
    receipt_id: uuid.UUID | None = None


class LabelsOut(ApiModel):
    status: str
    labels: int
    message: str


@router.post("/labels:print", response_model=LabelsOut)
def print_labels(
    body: LabelsIn,
    actor: Actor = Depends(require(Perm.CATALOGUE_EDIT)),
    session: Session = Depends(get_session, scope="function"),
) -> LabelsOut:
    """Print barcode labels; quantity defaults in the UI to the quantity received (INV-07)."""
    store = get_store(session, actor.store_id)
    labels = []
    for item in body.items:
        v = svc.get_variant(session, item.variant_id)
        primary = next((b.value for b in v.barcodes if b.is_primary), v.item_code)
        labels.append(
            LabelData(
                store.name,
                v.item_code,
                primary,
                v.product.name[:30],
                " / ".join(str(x) for x in v.variant_attributes.values()),
                Decimal(v.selling_price),
                Decimal(v.mrp),
                item.quantity,
            )
        )
    printer = (store.printers or {}).get("label")
    total = sum(item.quantity for item in body.items)
    if not printer:
        raise DomainError("No label printer is set up in Settings > Printers", code="PRINTER_NOT_CONFIGURED")
    try:
        get_printer_driver().send(printer, render_tspl(labels))
    except PrinterError as exc:
        return LabelsOut(status="FAILED", labels=0, message=str(exc))
    audit.record(session, actor, "print_labels", "labels", body.receipt_id, after={"labels": total})
    return LabelsOut(status="PRINTED", labels=total, message=f"{total} labels sent to the printer")
