import type { Schemas } from "./client";

export type Invoice = Schemas["InvoiceOut"];
export type InvoiceLine = Schemas["app__modules__pos__api__router__LineOut"];
export type InvoiceSummary = Schemas["InvoiceSummary"];
export type PayOut = Schemas["PayOut"];
export type PaymentIn = Schemas["PaymentIn"];
export type Lookup = Schemas["LookupOut"];
export type Variant = Schemas["VariantOut"];
export type CustomerSummary = Schemas["CustomerSummary"];
export type Customer = Schemas["CustomerOut"];
export type Product = Schemas["ProductOut"];
export type ProductSummary = Schemas["ProductSummary"];
export type Category = Schemas["CategoryOut"];
export type EffectiveAttribute = Schemas["EffectiveAttribute"];
export type Supplier = Schemas["SupplierOut"];
export type Receipt = Schemas["ReceiptOut"];
export type StockRow = Schemas["StockOut"];
export type CountSession = Schemas["SessionOut"];
export type CountLine = Schemas["app__modules__counting__api__router__LineOut"];
export type Variance = Schemas["VarianceOut"];
export type Offer = Schemas["OfferOut"];
export type OfferIn = Schemas["OfferIn"];
export type Campaign = Schemas["CampaignOut"];
export type Segment = Schemas["SegmentOut"];
export type Feedback = Schemas["FeedbackOut"];
export type CreditNote = Schemas["CreditNoteOut"];
export type Store = Schemas["StoreOut"];
export type User = Schemas["UserOut"];
export type Role = Schemas["RoleOut"];
export type Backup = Schemas["BackupOut"];
export type Integration = Schemas["IntegrationOut"];
export type Audit = Schemas["AuditOut"];
export type Page<T> = { items: T[]; nextCursor?: string | null };

export interface ReportResult {
  title: string;
  interpretation?: string;
  columns: string[];
  rows: Array<Array<string | number | null>>;
  chart: "line" | "bar" | "pie" | "table";
  plan?: Record<string, unknown>;
}
