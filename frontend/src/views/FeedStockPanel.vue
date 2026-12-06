<template>
  <section class="stock-panel" data-testid="feed-stock-panel">
    <div class="stock-panel-head">
      <h3>饲料库存差额回执</h3>
      <p class="page-desc">
        按公斤统一核算：只计已确认到货与已确认投喂，草稿、待确认、已撤回不计入净额。
      </p>
    </div>

    <form class="filter-bar stock-query" @submit.prevent="queryStock">
      <label class="filter-item">
        <span>饲料类型</span>
        <input v-model="feedType" data-testid="stock-feed-type" placeholder="如：膨化配合饲料" />
      </label>
      <button class="btn primary" data-testid="stock-query" type="submit">查询库存差额</button>
    </form>

    <div v-if="stock" class="stock-receipt" data-testid="stock-receipt">
      <div class="stat-row">
        <article class="stat-card">
          <span class="stat-label">回执编号</span>
          <strong class="stat-value">{{ stock.receipt_no }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">已确认到货</span>
          <strong class="stat-value">{{ stock.total_purchased_kg }}kg</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">已确认投喂</span>
          <strong class="stat-value">{{ stock.total_fed_kg }}kg</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">库存净额</span>
          <strong class="stat-value">{{ stock.remaining_kg }}kg</strong>
        </article>
      </div>
      <p class="stock-breakdown" data-testid="stock-breakdown">
        不计入净额：草稿采购 {{ stock.breakdown.draft_purchase_kg }}kg、
        待确认采购 {{ stock.breakdown.pending_purchase_kg }}kg、
        待确认投喂 {{ stock.breakdown.pending_fed_kg }}kg、
        已撤回投喂 {{ stock.breakdown.withdrawn_fed_kg }}kg；
        已撤回采购中已交付 {{ stock.breakdown.withdrawn_purchase_delivered_kg }}kg 仍计消耗、
        未交付 {{ stock.breakdown.withdrawn_purchase_undelivered_kg }}kg 待仓库复核、
        已恢复 {{ stock.breakdown.restored_kg }}kg。
      </p>

      <div v-if="stock.conflicts.length" class="stock-conflicts" data-testid="stock-conflicts">
        <h4>待领出库与同批撤回冲突（{{ stock.conflicts.length }}）</h4>
        <article v-for="conflict in stock.conflicts" :key="conflict.purchase_id" class="conflict-card">
          <p>
            采购批次 #{{ conflict.purchase_id }}（出料号 {{ conflict.出料号 }}，{{ conflict.供应商 }}）：
            交付状态「{{ conflict.delivery_state }}」，已交付 {{ conflict.delivered_kg }}kg /
            未交付 {{ conflict.undelivered_kg }}kg
            <template v-if="conflict.pending_feed_log_ids.length">
              ，关联待领出库单：{{ conflict.pending_feed_log_ids.join('、') }}
            </template>
          </p>
          <ul>
            <li v-for="hint in conflict.verify" :key="hint">{{ hint }}</li>
          </ul>
        </article>
      </div>
    </div>

    <form
      v-if="moduleKey === 'feed_purchase'"
      class="filter-bar stock-report"
      data-testid="delivery-report-form"
      @submit.prevent="submitReport"
    >
      <h4 class="stock-report-title">出料台补报实际交付（撤回办理中凭原出料号登记）</h4>
      <label class="filter-item">
        <span>原出料号</span>
        <input v-model="report.出料号" data-testid="report-discharge-no" placeholder="如：PO-3" />
      </label>
      <label class="filter-item">
        <span>实际交付kg</span>
        <input v-model="report.实际交付kg" data-testid="report-amount" placeholder="如：100" />
      </label>
      <label class="filter-item">
        <span>投喂区域</span>
        <input v-model="report.投喂区域" data-testid="report-zone" placeholder="如：AQUA-001" />
      </label>
      <label class="filter-item">
        <span>操作员</span>
        <input v-model="report.操作员" data-testid="report-operator" placeholder="出料台" />
      </label>
      <button class="btn" data-testid="report-submit" type="submit">补报交付</button>
    </form>

    <p v-if="message" class="stock-message" data-testid="stock-message">{{ message }}</p>
  </section>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'

import { getFeedAvailability, reportFeedDelivery } from '@/api/backend-service'
import type { FeedAvailability } from '@/data/types'

const props = defineProps<{ moduleKey: string; refreshKey: number }>()

const feedType = ref('')
const stock = ref<FeedAvailability | null>(null)
const message = ref('')
const report = ref({ 出料号: '', 实际交付kg: '', 投喂区域: '', 操作员: '' })

async function queryStock() {
  message.value = ''
  if (!feedType.value.trim()) {
    message.value = '请先填写饲料类型'
    return
  }
  try {
    const result = await getFeedAvailability(feedType.value.trim())
    if (!result.ok || !result.availability) {
      message.value = result.message ?? '库存差额查询失败'
      return
    }
    stock.value = result.availability
  } catch (error) {
    message.value = error instanceof Error ? error.message : '库存差额查询失败'
  }
}

async function submitReport() {
  message.value = ''
  const amount = Number(report.value.实际交付kg)
  if (!report.value.出料号.trim() || !Number.isFinite(amount) || amount <= 0) {
    message.value = '请填写原出料号和大于0的实际交付量'
    return
  }
  try {
    const result = await reportFeedDelivery({
      出料号: report.value.出料号.trim(),
      实际交付kg: amount,
      投喂区域: report.value.投喂区域.trim(),
      操作员: report.value.操作员.trim(),
    })
    message.value = result.message
    if (result.ok && stock.value) await queryStock()
  } catch (error) {
    message.value = error instanceof Error ? error.message : '补报交付失败'
  }
}

// 页面上完成登记/动作后刷新回执，保证仓管看到的是最新差额
watch(
  () => props.refreshKey,
  () => {
    if (stock.value) void queryStock()
  },
)
</script>
