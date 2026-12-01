<template>
  <section class="reconcile-panel" data-testid="reconcile-panel">
    <header class="rp-head">
      <div>
        <h2 class="rp-title">浇筑送检核销 · 交付待办</h2>
        <p class="rp-desc">
          方量 &lt; 50 需 1 组、≥ 50 需 2 组；试块按浇筑编号+配合比核销，未签发不计合格，不合格释放名额可续领。
        </p>
      </div>
      <RouterLink class="btn primary rp-link" data-testid="open-full-workbench" to="/pour-inspection">
        进入浇筑送检核销工作台
      </RouterLink>
    </header>

    <p v-if="message" class="rp-message" :class="`rp-message-${message.kind}`" data-testid="reconcile-message">
      {{ message.text }}
    </p>

    <div class="table-scroll">
      <table class="data-table">
        <thead>
          <tr>
            <th>浇筑编号</th>
            <th>部位</th>
            <th>当前方量/配比</th>
            <th>要求</th>
            <th>合格</th>
            <th>在办</th>
            <th>不合格</th>
            <th>还能派</th>
            <th>缺合格</th>
            <th>交付状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="p in pours" :key="p.pour_id" :data-testid="`reconcile-pour-${p.pour_id}`">
            <td class="rp-strong">{{ p.pour_no }}</td>
            <td>{{ p.location || '—' }}</td>
            <td>{{ p.volume_text }} 方 / {{ p.mix_ratio }}</td>
            <td>{{ p.required_groups }} 组</td>
            <td class="rp-ok">{{ p.counts.qualified }}</td>
            <td class="rp-live">{{ p.counts.in_progress }}</td>
            <td class="rp-bad">{{ p.counts.failed }}</td>
            <td>{{ p.counts.remaining_slots }}</td>
            <td class="rp-missing">{{ p.counts.missing_qualified }}</td>
            <td>
              <span class="rp-badge" :class="p.status === '已交付' ? 'rp-badge-ok' : p.deliverable ? 'rp-badge-ready' : 'rp-badge-wait'">
                {{ p.status === '已交付' ? '已交付' : p.deliverable ? '可交付' : '待核销' }}
              </span>
            </td>
            <td class="row-actions">
              <button
                class="link"
                :data-testid="`panel-deliver-${p.pour_id}`"
                type="button"
                :disabled="!p.deliverable || busy === `deliver-${p.pour_id}`"
                @click="deliver(p)"
              >
                办理交付
              </button>
              <RouterLink class="link" :to="`/pour-inspection?pour=${p.pour_id}`">核销明细</RouterLink>
            </td>
          </tr>
          <tr v-if="!pours.length">
            <td colspan="11" class="empty-state">还没有浇筑核销单，可在核销工作台登记 P32 等浇筑单。</td>
          </tr>
        </tbody>
      </table>
    </div>

    <h3 class="rp-subtitle">待签发 / 在办试块队列（检测报告侧可直接签发结论）</h3>
    <div class="table-scroll">
      <table class="data-table">
        <thead>
          <tr>
            <th>试块编号</th>
            <th>浇筑编号</th>
            <th>配合比</th>
            <th>送检人</th>
            <th>状态</th>
            <th>报告编号</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="b in liveBlocks" :key="b.id" :data-testid="`panel-block-${b.id}`" :data-status="b.status">
            <td class="rp-strong">{{ b.block_no }}</td>
            <td>{{ b.pour_no }}</td>
            <td>{{ b.mix_ratio }}</td>
            <td>{{ b.sender || '—' }}</td>
            <td><span class="rp-badge rp-badge-live">{{ b.status }}</span></td>
            <td>{{ b.report_no || '待签发生成' }}</td>
            <td class="row-actions">
              <button
                v-if="b.status === '已登记'"
                class="link"
                :data-testid="`panel-receive-${b.id}`"
                type="button"
                @click="receive(b)"
              >
                接收
              </button>
              <template v-if="['已受理', '待签发'].includes(b.status)">
                <button class="link rp-link-ok" :data-testid="`panel-pass-${b.id}`" type="button" @click="issue(b, '合格')">
                  签发合格
                </button>
                <button class="link rp-link-bad" :data-testid="`panel-fail-${b.id}`" type="button" @click="issue(b, '不合格')">
                  签发不合格
                </button>
              </template>
            </td>
          </tr>
          <tr v-if="!liveBlocks.length">
            <td colspan="7" class="empty-state">没有在办未签发的试块组。</td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { piApi } from '@/api/pour-inspection'

const overview = ref<any>(null)
const busy = ref('')
const message = ref<{ kind: 'ok' | 'error'; text: string } | null>(null)

const pours = computed<any[]>(() => overview.value?.pours ?? [])
const liveBlocks = computed<any[]>(() =>
  (overview.value?.blocks ?? []).filter((b: any) =>
    ['已登记', '已受理', '待签发'].includes(b.status),
  ),
)

async function reload() {
  try {
    overview.value = await piApi.overview()
  } catch (error) {
    message.value = { kind: 'error', text: error instanceof Error ? error.message : '核销待办读取失败' }
  }
}

async function withBusy(key: string, fn: () => Promise<any>) {
  if (busy.value) return
  busy.value = key
  try {
    const result = await fn()
    if (result && result.ok === false) {
      message.value = { kind: 'error', text: result.message || '操作未通过规则核对' }
    } else {
      message.value = { kind: 'ok', text: result?.message || '操作完成，交付待办已同步' }
    }
    await reload()
  } catch (error) {
    message.value = { kind: 'error', text: error instanceof Error ? error.message : '操作失败' }
  } finally {
    busy.value = ''
  }
}

function deliver(p: any) {
  void withBusy(`deliver-${p.pour_id}`, () => piApi.deliver(p.pour_id, '施工员交接'))
}

function receive(b: any) {
  void withBusy(`recv-${b.id}`, () => piApi.receiveBlock(b.id))
}

function issue(b: any, result: '合格' | '不合格') {
  void withBusy(`issue-${b.id}`, () => piApi.issueBlock(b.id, { result, actor: '试验室签发员' }))
}

onMounted(reload)

defineExpose({ reload })
</script>

<style scoped>
.reconcile-panel { background: #fff; border: 1px solid var(--border, #cfdbd5); border-radius: 12px; padding: 18px 20px; margin: 18px 0 26px; }
.rp-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; flex-wrap: wrap; }
.rp-title { font-size: 21px; margin: 0 0 4px; letter-spacing: -0.02em; color: #192e27; }
.rp-desc { color: var(--muted, #50665e); font-size: 13px; margin: 0; max-width: 760px; line-height: 1.7; }
.rp-link { text-decoration: none; white-space: nowrap; display: inline-flex; align-items: center; }
.rp-message { border-radius: 8px; padding: 9px 12px; font-size: 13px; margin: 12px 0; border: 1px solid; }
.rp-message-ok { background: #ecfdf3; border-color: #abefc6; color: #067647; }
.rp-message-error { background: #fef3f2; border-color: #fecdca; color: #b42318; }
.rp-subtitle { font-size: 15px; margin: 18px 0 8px; color: #192e27; }
.rp-strong { font-weight: 700; white-space: nowrap; }
.rp-ok { color: #067647; font-weight: 700; }
.rp-live { color: #175cd3; font-weight: 700; }
.rp-bad { color: #b42318; font-weight: 700; }
.rp-missing { color: #b42318; font-weight: 700; }
.rp-badge { display: inline-block; border-radius: 999px; padding: 2px 10px; font-size: 11.5px; border: 1px solid transparent; white-space: nowrap; }
.rp-badge-ok { background: #ecfdf3; color: #067647; border-color: #abefc6; }
.rp-badge-ready { background: #e6ede7; color: #173c32; border-color: #9fc3b0; }
.rp-badge-wait { background: #f4f3ff; color: #5925dc; border-color: #d9d6fe; }
.rp-badge-live { background: #eff8ff; color: #175cd3; border-color: #b2ddff; }
.rp-link-ok { color: #067647; }
.rp-link-bad { color: #b42318; }
</style>
