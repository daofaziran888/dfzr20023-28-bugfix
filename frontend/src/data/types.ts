/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

/** 饲料库存差额回执：待领出库与同批撤回的冲突明细。 */
export type FeedStockConflict = {
  purchase_id: number
  出料号: string
  供应商: string
  delivered_kg: number
  undelivered_kg: number
  delivery_state: string
  pending_feed_log_ids: number[]
  verify: string[]
}

/** 饲料库存差额回执（公斤口径，只计已确认到货与已确认投喂）。 */
export type FeedAvailability = {
  feed_type: string
  unit: string
  receipt_no: string
  total_purchased_kg: number
  total_fed_kg: number
  remaining_kg: number
  net_kg: number
  breakdown: Record<string, number>
  conflicts: FeedStockConflict[]
}

export type FeedAvailabilityResult = {
  ok: boolean
  message?: string
  availability?: FeedAvailability
}

export type DeliveryReportResult = {
  ok: boolean
  message: string
  entry?: EntryRow
}
