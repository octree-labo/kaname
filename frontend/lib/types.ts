/**
 * バックエンド（FastAPI/Pydantic）が返すレスポンスの型。
 *
 * 注意: 数量・金額などの Decimal 系フィールドは、Pydantic v2 のデフォルト挙動により
 * JSON化されると "10.000" のような文字列で返る。GET系(*Out)は string、
 * フォーム送信で組み立てる POST/PATCH ボディ(*In)は number として扱う。
 */

export type PartnerType = "customer" | "supplier" | "both";
export type ApprovalStatus = "draft" | "pending" | "approved" | "rejected";
export type DocumentStatus = "draft" | "confirmed" | "cancelled";
export type PriceType = "sales" | "purchase";
export type AllocationStage = "quotation" | "order" | "sales";
export type UserRole = "owner" | "member";
/** guest はDB非管理の閲覧専用ロール（/auth/guest で無認証入室） */
export type Viewer = UserRole | "guest";
export type UserStatus = "pending" | "approved" | "rejected";
/** 金額端数処理区分: floor=切り捨て / ceil=切り上げ / round=四捨五入 */
export type RoundingType = "floor" | "ceil" | "round";

export interface PartnerDetailOut {
  id: number;
  partnerId: number;
  effectiveDate: string;
  name: string;
  nameKana: string | null;
  representativeName: string | null;
  postalCode: string | null;
  address: string | null;
  phone: string | null;
  fax: string | null;
  email: string | null;
  contactPerson: string | null;
  creditLimit: string | null;
  remarks: string | null;
  createdAt: string;
}

export interface PartnerDetailIn {
  effectiveDate: string;
  name: string;
  nameKana?: string;
  representativeName?: string;
  postalCode?: string;
  address?: string;
  phone?: string;
  fax?: string;
  email?: string;
  contactPerson?: string;
  creditLimit?: number;
  remarks?: string;
}

export interface PartnerOut {
  id: number;
  partnerCode: string;
  partnerType: PartnerType;
  roundingType: RoundingType;
  isActive: boolean;
  createdAt: string;
  updatedAt: string;
}

export interface PartnerWithCurrentDetailOut extends PartnerOut {
  currentDetail: PartnerDetailOut | null;
}

export interface ProductOut {
  id: number;
  productCode: string;
  name: string;
  category: string | null;
  unit: string;
  defaultSupplierId: number | null;
  isActive: boolean;
}

export interface WarehouseOut {
  id: number;
  warehouseCode: string;
  name: string;
}

export interface PriceMasterOut {
  id: number;
  priceType: PriceType;
  partnerId: number | null;
  partnerCode: string | null;
  partnerName: string | null;
  productId: number;
  productCode: string | null;
  productName: string | null;
  unitPrice: string;
  effectiveStartDate: string;
  effectiveEndDate: string | null;
}

export interface TransactionHistoryItem {
  type: string;
  documentNo: string;
  documentDate: string;
  amount: string;
  status: string;
}

export interface TransactionHistoryResponse {
  data: TransactionHistoryItem[];
  meta: { page: number; pageSize: number; totalCount: number };
}

// ------------------------------------------------------------
// 伝票共通（見積〜支払）
// ------------------------------------------------------------
export interface LineBase {
  id: number;
  lineNo: number;
  productId?: number;
  productCode?: string | null;
  productName?: string | null;
  quantity?: string | null;
  unitPrice?: string | null;
  amount: string;
}

export interface QuotationLineOut extends LineBase {
  quotationId: number;
  productId: number;
  quantity: string | null;
  unitPrice: string | null;
  roundingType: RoundingType;
}

export interface QuotationLineWithRemainingOut extends QuotationLineOut {
  orderedQty: string;
  remainingQty: string;
}

export interface QuotationOut {
  id: number;
  quotationNo: string;
  partnerId: number;
  partnerCode: string | null;
  partnerName: string | null;
  quotationDate: string;
  expiryDate: string | null;
  conditionText: string | null;
  approvalStatus: ApprovalStatus;
  approvedBy: number | null;
  approvedAt: string | null;
}

export interface QuotationDetailOut extends QuotationOut {
  lines: QuotationLineOut[];
}

export interface OrderLineOut extends LineBase {
  orderId: number;
  quotationLineId: number | null;
  productId: number;
  quantity: string | null;
  unitPrice: string | null;
  roundingType: RoundingType;
}

export interface OrderLineWithRemainingOut extends OrderLineOut {
  purchaseOrderedQty: string;
  remainingQtyForPurchase: string;
  soldQty: string;
  remainingQtyForSales: string;
}

export interface OrderOut {
  id: number;
  orderNo: string;
  partnerId: number;
  partnerCode: string | null;
  partnerName: string | null;
  orderDate: string;
  status: DocumentStatus;
}

export interface OrderDetailOut extends OrderOut {
  lines: OrderLineOut[];
}

export interface PurchaseOrderLineOut extends LineBase {
  purchaseOrderId: number;
  orderLineId: number | null;
  productId: number;
  quantity: string | null;
  unitPrice: string | null;
  roundingType: RoundingType;
}

export interface PurchaseOrderLineWithRemainingOut extends PurchaseOrderLineOut {
  purchasedQty: string;
  remainingQty: string;
}

export interface PurchaseOrderOut {
  id: number;
  purchaseOrderNo: string;
  partnerId: number;
  partnerCode: string | null;
  partnerName: string | null;
  orderDate: string;
  status: DocumentStatus;
}

export interface PurchaseOrderDetailOut extends PurchaseOrderOut {
  lines: PurchaseOrderLineOut[];
}

export interface PurchaseLineOut extends LineBase {
  purchaseId: number;
  purchaseOrderLineId: number | null;
  productId: number;
  quantity: string | null;
  unitPrice: string | null;
  roundingType: RoundingType;
}

export interface PurchaseOut {
  id: number;
  purchaseNo: string;
  partnerId: number;
  partnerCode: string | null;
  partnerName: string | null;
  purchaseDate: string;
  status: DocumentStatus;
}

export interface PurchaseDetailOut extends PurchaseOut {
  lines: PurchaseLineOut[];
}

export interface SalesLineOut extends LineBase {
  salesId: number;
  orderLineId: number | null;
  productId: number;
  quantity: string | null;
  unitPrice: string | null;
  roundingType: RoundingType;
}

export interface SalesOut {
  id: number;
  salesNo: string;
  partnerId: number;
  partnerCode: string | null;
  partnerName: string | null;
  salesDate: string;
  status: DocumentStatus;
}

export interface SalesDetailOut extends SalesOut {
  lines: SalesLineOut[];
}

export interface ReceiptLineOut extends LineBase {
  receiptId: number;
  salesLineId: number | null;
}

export interface ReceiptOut {
  id: number;
  receiptNo: string;
  partnerId: number;
  partnerCode: string | null;
  partnerName: string | null;
  receiptDate: string;
  paymentMethod: string | null;
  status: DocumentStatus;
}

export interface ReceiptDetailOut extends ReceiptOut {
  lines: ReceiptLineOut[];
}

export interface PaymentLineOut extends LineBase {
  paymentId: number;
  purchaseLineId: number | null;
}

export interface PaymentOut {
  id: number;
  paymentNo: string;
  partnerId: number;
  partnerCode: string | null;
  partnerName: string | null;
  paymentDate: string;
  paymentMethod: string | null;
  status: DocumentStatus;
}

export interface PaymentDetailOut extends PaymentOut {
  lines: PaymentLineOut[];
}

export interface InventoryStockOut {
  productId: number;
  productCode: string | null;
  productName: string | null;
  warehouseId: number;
  warehouseCode: string | null;
  warehouseName: string | null;
  quantityOnHand: string;
}

export interface InventoryAllocationOut {
  id: number;
  allocationStage: AllocationStage;
  quotationLineId: number | null;
  orderLineId: number | null;
  salesLineId: number | null;
  productId: number;
  productCode: string | null;
  productName: string | null;
  warehouseId: number | null;
  warehouseCode: string | null;
  warehouseName: string | null;
  quantity: string;
}

export interface CurrentUser {
  email: string | null;
  name: string | null;
  role: Viewer;
}

export interface AdminUserOut {
  id: number;
  employeeCode: string;
  name: string;
  email: string;
  role: UserRole;
  status: UserStatus;
  createdAt: string;
}

export interface InventoryAvailabilityOut {
  productId: number;
  productCode: string;
  productName: string;
  unit: string;
  onHand: string;
  allocated: string;
  incoming: string;
  available: string;
}

/** 残のある上位明細（下位伝票の作成で「上位伝票から取り込む」に使う） */
export interface OpenLineOut {
  lineId: number;
  documentId: number;
  documentNo: string;
  documentDate: string;
  partnerId: number;
  partnerName: string | null;
  lineNo: number;
  productId: number;
  productCode: string | null;
  productName: string | null;
  quantity: string | null;
  unitPrice: string | null;
  amount: string;
  remainingQty: string | null;
  remainingAmount: string | null;
}

export interface InventoryMovementOut {
  id: number;
  productId: number;
  productCode: string | null;
  productName: string | null;
  warehouseId: number;
  warehouseCode: string | null;
  warehouseName: string | null;
  quantity: string;
  movementType: "purchase" | "sales" | string;
  documentId: number | null;
  documentNo: string | null;
  documentDate: string | null;
  migrated: boolean;
  createdAt: string;
}

/** 注文文から作った受注伝票の下書きの明細（PLaMo） */
export interface OrderImportLineOut {
  itemText: string;
  productId: number | null;
  productCode: string | null;
  productName: string | null;
  productUnit: string | null;
  quantity: string | null;
  unitText: string | null;
  unitPrice: string | null;
  /** price_master: 販売単価マスタ / order_text: 注文文に書かれた単価 */
  priceSource: "price_master" | "order_text" | null;
  /** exact: 名前がはっきり一致 / fuzzy: 名前の近さで探した（要確認） */
  matchedBy: "exact" | "fuzzy" | null;
  needsReview: boolean;
  notes: string[];
}

/** 注文文から作った受注伝票の下書き（POST /api/orders/import-text） */
export interface OrderImportOut {
  partnerId: number | null;
  partnerCode: string | null;
  partnerName: string | null;
  customerText: string | null;
  partnerMatchedBy: "exact" | "fuzzy" | null;
  deliveryDate: string | null;
  deliveryText: string | null;
  remarks: string | null;
  lines: OrderImportLineOut[];
  warnings: string[];
}
