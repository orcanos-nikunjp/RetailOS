from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.shared.db.base import Base, Entity

S = {"schema": "catalogue"}


class Category(Entity, Base):
    """Department -> category -> sub-category tree (any depth). Level 0 is a department."""

    __tablename__ = "category"
    __table_args__ = (UniqueConstraint("parent_id", "code"), S)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("catalogue.category.id"), index=True)
    code: Mapped[str] = mapped_column(String(10))
    name: Mapped[str] = mapped_column(String(80))
    level: Mapped[int] = mapped_column(default=0)
    hsn_default: Mapped[str | None] = mapped_column(String(8))
    gst_rate_default: Mapped[Decimal | None] = mapped_column()
    size_chart: Mapped[str | None] = mapped_column(String(40))
    is_active: Mapped[bool] = mapped_column(default=True)


class AttributeDefinition(Entity, Base):
    __tablename__ = "attribute_definition"
    __table_args__ = (UniqueConstraint("category_id", "name"), S)
    category_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("catalogue.category.id"), index=True)
    name: Mapped[str] = mapped_column(String(40))
    label: Mapped[str] = mapped_column(String(80))
    data_type: Mapped[str] = mapped_column(String(20))
    options: Mapped[list[Any]] = mapped_column(default=list)
    is_required: Mapped[bool] = mapped_column(default=False)
    is_variant: Mapped[bool] = mapped_column(default=False)
    sort_order: Mapped[int] = mapped_column(default=0)


class Product(Entity, Base):
    __tablename__ = "product"
    __table_args__ = (
        Index("ix_product_name_trgm", "name", postgresql_using="gin", postgresql_ops={"name": "gin_trgm_ops"}),
        S,
    )
    category_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("catalogue.category.id"), index=True)
    department_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("catalogue.category.id"), index=True)
    style_code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(160))
    brand: Mapped[str | None] = mapped_column(String(80), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    ai_description: Mapped[dict[str, Any] | None] = mapped_column(default=None)
    hsn: Mapped[str] = mapped_column(String(8))
    gst_rate: Mapped[Decimal] = mapped_column()
    attributes: Mapped[dict[str, Any]] = mapped_column(default=dict)
    tags: Mapped[list[Any]] = mapped_column(default=list)
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("inventory.supplier.id"))
    unit: Mapped[str] = mapped_column(String(10), default="PCS")
    is_active: Mapped[bool] = mapped_column(default=True)
    variants: Mapped[list[ProductVariant]] = relationship(
        back_populates="product", lazy="selectin", order_by="ProductVariant.item_code"
    )
    images: Mapped[list[ProductImage]] = relationship(
        lazy="selectin", order_by="ProductImage.sort_order", cascade="all, delete-orphan"
    )


class ProductVariant(Entity, Base):
    __tablename__ = "product_variant"
    __table_args__ = (
        Index(
            "ix_variant_code_trgm",
            "item_code",
            postgresql_using="gin",
            postgresql_ops={"item_code": "gin_trgm_ops"},
        ),
        S,
    )
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("catalogue.product.id"), index=True)
    item_code: Mapped[str] = mapped_column(String(60), unique=True)
    variant_attributes: Mapped[dict[str, Any]] = mapped_column(default=dict)
    cost_price: Mapped[Decimal] = mapped_column()
    selling_price: Mapped[Decimal] = mapped_column()
    mrp: Mapped[Decimal] = mapped_column()
    reorder_level: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    is_active: Mapped[bool] = mapped_column(default=True)
    product: Mapped[Product] = relationship(back_populates="variants", lazy="joined")
    barcodes: Mapped[list[Barcode]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class Barcode(Entity, Base):
    __tablename__ = "barcode"
    __table_args__ = S
    variant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("catalogue.product_variant.id"), index=True)
    value: Mapped[str] = mapped_column(String(48), unique=True)
    type: Mapped[str] = mapped_column(String(10))
    is_primary: Mapped[bool] = mapped_column(default=False)


class ProductImage(Entity, Base):
    __tablename__ = "product_image"
    __table_args__ = S
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("catalogue.product.id"), index=True)
    file_key: Mapped[str] = mapped_column(String(200))
    thumbnail_key: Mapped[str] = mapped_column(String(200))
    angle: Mapped[str] = mapped_column(String(20), default="front")
    sort_order: Mapped[int] = mapped_column(default=0)
    is_main: Mapped[bool] = mapped_column(default=False)


class PriceRule(Entity, Base):
    """GST slabs by price band, scoped to categories (or all with category_id NULL)."""

    __tablename__ = "price_rule"
    __table_args__ = S
    name: Mapped[str] = mapped_column(String(120))
    category_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("catalogue.category.id"))
    slabs: Mapped[list[Any]] = mapped_column(default=list)
    is_active: Mapped[bool] = mapped_column(default=True)


class CodeSequence(Base):
    """Running numbers per code prefix; incremented under a row lock and never reused."""

    __tablename__ = "code_sequence"
    __table_args__ = S
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    last_value: Mapped[int] = mapped_column(default=0)
