import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  DeliveryReportResult,
  EntryRow,
  FeedAvailabilityResult,
  OverviewResult,
  PageResult,
} from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

/** 查询饲料库存差额回执：仓管确认领用前据此核对到货、已用与余量。 */
export async function getFeedAvailability(feedType: string): Promise<FeedAvailabilityResult> {
  const response = await request(`/api/cross/feed/availability?feed_type=${encodeURIComponent(feedType)}`)
  return await response.json()
}

/** 出料台凭原出料号补报实际交付，生成待确认投喂批次回投喂端核验。 */
export async function reportFeedDelivery(payload: {
  出料号: string
  实际交付kg: number
  饲料类型?: string
  投喂区域?: string
  操作员?: string
}): Promise<DeliveryReportResult> {
  const response = await request('/api/cross/feed/delivery_report', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}
