<template>
  <section class="page pi-page" data-testid="pour-inspection-page">
    <header class="page-head">
      <div>
        <h2>浇筑送检核销</h2>
        <p class="page-desc">
          按浇筑方量阈值办理送检登记，每笔浇筑生成一份<b>浇筑送检欠件凭据</b>；
          试块按「同一浇筑编号 + 同一配合比」核销，一个试块编号只抵一组；
          未签发件只作在办占位、不计合格，不合格释放的名额可由其他送检人续领。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-pour-create" type="button" @click="openCreatePour">
          登记浇筑单
        </button>
        <button class="btn" data-testid="pi-refresh" type="button" @click="refresh()">刷新</button>
      </div>
    </header>

    <div class="rule-banner" data-testid="rule-banner">
      <div class="rule-chips">
        <span class="rule-chip">方量 &lt; 50 方 → 需 <b>1</b> 组</span>
        <span class="rule-chip">方量 ≥ 50 方（含 50）→ 需 <b>2</b> 组</span>
        <span class="rule-chip">核销键：浇筑编号 + 配合比</span>
        <span class="rule-chip">未签发 = 在办占位 ≠ 合格</span>
      </div>
      <div class="rule-check">
        <label for="rule-volume-input">方量阈值核对</label>
        <input
          id="rule-volume-input"
          v-model="checkVolume"
          data-testid="rule-check-input"
          placeholder="输入方量，如 49 或 50"
          @keyup.enter="runRuleCheck()"
        />
        <button class="btn" data-testid="rule-check-49" type="button" @click="quickRule(49)">录 49 方核对</button>
        <button class="btn" data-testid="rule-check-50" type="button" @click="quickRule(50)">录 50 方核对</button>
        <button class="btn primary" data-testid="rule-check-run" type="button" @click="runRuleCheck()">核对</button>
        <span class="rule-result" data-testid="rule-check-result" :class="{ 'rule-error': ruleInfo?.error }">
          {{ ruleResultText }}
        </span>
      </div>
    </div>

    <div v-if="message" class="pi-message" :class="`pi-message-${message.kind}`" data-testid="pi-message" role="status">
      <span>{{ message.text }}</span>
      <button class="pi-message-close" type="button" aria-label="关闭提示" @click="message = null">×</button>
    </div>

    <div class="stat-row pi-stats">
      <article class="stat-card" data-testid="stat-pour-total">
        <span class="stat-label">浇筑单</span>
        <strong class="stat-value">{{ stats.pour_total ?? 0 }}</strong>
      </article>
      <article class="stat-card" data-testid="stat-delivered">
        <span class="stat-label">已交付部位</span>
        <strong class="stat-value">{{ stats.delivered ?? 0 }}</strong>
      </article>
      <article class="stat-card" data-testid="stat-qualified">
        <span class="stat-label">合格签发试块组</span>
        <strong class="stat-value">{{ stats.qualified_total ?? 0 }}</strong>
      </article>
      <article class="stat-card" data-testid="stat-inprogress">
        <span class="stat-label">试验在办（未签发）</span>
        <strong class="stat-value">{{ stats.in_progress_total ?? 0 }}</strong>
      </article>
      <article class="stat-card" data-testid="stat-failed">
        <span class="stat-label">不合格释放组</span>
        <strong class="stat-value">{{ stats.failed_total ?? 0 }}</strong>
      </article>
      <article class="stat-card" data-testid="stat-missing">
        <span class="stat-label">实际缺合格报告（合计）</span>
        <strong class="stat-value">{{ stats.missing_qualified_total ?? 0 }}</strong>
      </article>
    </div>

    <div class="pi-layout">
      <section class="pi-panel" data-testid="pour-list-panel">
        <div class="pi-panel-head">
          <h3>浇筑单 · 欠件凭据列表</h3>
          <span class="pi-hint">点击「凭据」查看核销明细</span>
        </div>
        <div class="table-scroll">
          <table class="data-table pi-table">
            <thead>
              <tr>
                <th>浇筑编号</th>
                <th>浇筑部位</th>
                <th>当前方量/配比</th>
                <th>要求</th>
                <th>合格/在办/缺</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="p in pours"
                :key="p.pour_id"
                :data-testid="`pour-row-${p.pour_id}`"
                :class="{ 'pi-row-selected': selectedId === p.pour_id }"
              >
                <td class="pi-strong">{{ p.pour_no }}</td>
                <td>{{ p.location || '—' }}</td>
                <td>{{ p.volume_text }} 方 / {{ p.mix_ratio }}<br /><span class="pi-sub">第 {{ p.revision }} 版</span></td>
                <td data-testid="pour-required">{{ p.required_groups }} 组</td>
                <td>
                  <span class="pi-ok">{{ p.counts.qualified }}</span> /
                  <span class="pi-live">{{ p.counts.in_progress }}</span> /
                  <span class="pi-missing">{{ p.counts.missing_qualified }}</span>
                  <br /><span class="pi-sub">还能派 {{ p.counts.remaining_slots }} · 不合格 {{ p.counts.failed }}</span>
                </td>
                <td>
                  <span class="pi-badge" :class="p.deliverable ? 'badge-ok' : 'badge-wait'">{{ p.status }}</span>
                  <span v-if="p.deliverable && p.status !== '已交付'" class="pi-badge badge-ready">可交付</span>
                </td>
                <td class="row-actions">
                  <button
                    class="link"
                    :data-testid="`select-pour-${p.pour_id}`"
                    type="button"
                    @click="selectPour(p)"
                  >
                    查看凭据
                  </button>
                </td>
              </tr>
              <tr v-if="!pours.length">
                <td colspan="7" class="empty-state">暂无浇筑单，先登记一笔砼浇筑（如 P32 / 48 方 / M1）</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="pi-panel pi-credential" data-testid="credential-card">
        <template v-if="cred">
          <div class="pi-panel-head">
            <h3>
              浇筑送检欠件凭据
              <span class="cred-no" data-testid="credential-no">{{ cred.credential_no }}</span>
            </h3>
            <span class="pi-badge" :class="cred.deliverable ? 'badge-ok' : 'badge-wait'" data-testid="cred-deliverable">
              {{ cred.status === '已交付' ? '已交付' : cred.deliverable ? '合格齐备 · 可交付' : '待核销' }}
            </span>
          </div>

          <div class="cred-meta">
            <span>浇筑编号：<b>{{ cred.pour_no }}</b></span>
            <span>部位：{{ cred.location || '—' }}</span>
            <span>当前方量：<b>{{ cred.volume_text }} 方</b></span>
            <span>配合比：<b>{{ cred.mix_ratio }}</b></span>
            <span>负责人：{{ cred.owner || '—' }}</span>
          </div>

          <div class="cred-metrics">
            <div class="cred-metric" data-testid="cred-required">
              <span>规则要求</span><strong>{{ cred.required_groups }} 组</strong>
            </div>
            <div class="cred-metric metric-ok" data-testid="cred-qualified">
              <span>已确认合格</span><strong>{{ cred.counts.qualified }} 组</strong>
            </div>
            <div class="cred-metric metric-live" data-testid="cred-inprogress">
              <span>试验在办（占位）</span><strong>{{ cred.counts.in_progress }} 组</strong>
            </div>
            <div class="cred-metric metric-bad" data-testid="cred-failed">
              <span>不合格已释放</span><strong>{{ cred.counts.failed }} 组</strong>
            </div>
            <div class="cred-metric metric-warn" data-testid="cred-remaining">
              <span>现在还能派</span><strong>{{ cred.counts.remaining_slots }} 组</strong>
            </div>
            <div class="cred-metric metric-missing" data-testid="cred-missing">
              <span>实际缺合格报告</span><strong>{{ cred.counts.missing_qualified }} 组</strong>
            </div>
          </div>

          <ul v-if="cred.blockers.length" class="gate-list gate-block" data-testid="cred-blockers">
            <li v-for="(item, idx) in cred.blockers" :key="`b-${idx}`">⛔ {{ item }}</li>
          </ul>
          <ul v-if="cred.notices.length" class="gate-list gate-notice" data-testid="cred-notices">
            <li v-for="(item, idx) in cred.notices" :key="`n-${idx}`">ℹ️ {{ item }}</li>
          </ul>

          <div class="cred-actions">
            <button class="btn" data-testid="open-correct" type="button" @click="openCorrect">
              更正方量/配合比
            </button>
            <button
              class="btn primary"
              data-testid="deliver-btn"
              type="button"
              :disabled="!cred.deliverable || busyKey === 'deliver'"
              @click="deliver"
            >
              {{ cred.status === '已交付' ? '再次办理交付（幂等）' : '凭欠件凭据办理交付' }}
            </button>
          </div>

          <div v-if="cred.waiting_requests.length" class="waiting-box" data-testid="waiting-box">
            <h4>名额不足的补送申请（不合格释放后可续领）</h4>
            <table class="data-table pi-table">
              <thead>
                <tr><th>申请</th><th>送检人</th><th>拟用试块编号</th><th>核对原因</th><th>操作</th></tr>
              </thead>
              <tbody>
                <tr v-for="r in cred.waiting_requests" :key="r.id" :data-testid="`waiting-row-${r.id}`">
                  <td>#{{ r.id }}（{{ r.mix_ratio }}）</td>
                  <td>{{ r.sender }}</td>
                  <td>{{ r.proposed_block_no || '待编号' }}</td>
                  <td class="pi-sub">{{ r.reason }}</td>
                  <td>
                    <button
                      class="link"
                      :data-testid="`claim-request-${r.id}`"
                      type="button"
                      :disabled="busyKey === `claim-${r.id}`"
                      @click="claimRequest(r)"
                    >
                      续领名额
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
        <p v-else class="empty-state">请先在左侧选择或登记一笔浇筑单。</p>
      </section>
    </div>

    <div class="pi-entry-grid">
      <section class="pi-panel entry-card" data-testid="block-register-entry">
        <h3>送检登记 · 试验员/送检员办组</h3>
        <p class="pi-hint">为当前浇筑单登记一组试块（同编号+同配比名额受阈值约束，试块编号全局唯一）。</p>
        <label class="create-field">
          <span>试块编号（一支试块一组）</span>
          <input v-model="regForm.block_no" data-testid="block-reg-no" placeholder="如 K-P32-M2-01" />
        </label>
        <label class="create-field">
          <span>配合比编号（留空取当前 {{ cred?.mix_ratio || '—' }}）</span>
          <input v-model="regForm.mix_ratio" data-testid="block-reg-mix" :placeholder="cred ? `默认 ${cred.mix_ratio}` : '如 M2'" />
        </label>
        <label class="create-field">
          <span>送检人</span>
          <input v-model="regForm.sender" data-testid="block-reg-sender" placeholder="如 送检员-孙二" />
        </label>
        <button
          class="btn primary"
          data-testid="block-register-submit"
          type="button"
          :disabled="!selectedId || busyKey === 'reg-block'"
          @click="registerBlock"
        >
          办理送检登记
        </button>
      </section>

      <section class="pi-panel entry-card" data-testid="report-quota-entry">
        <h3>检测报告入口 · 试验员领取送检名额</h3>
        <p class="pi-hint">从检测报告侧领取新名额时，系统按当前方量与配合比核对已受理申请是否先占组。</p>
        <button class="btn ghost" data-testid="quota-assess-btn" type="button" @click="assessQuota">
          核对当前名额判断
        </button>
        <p v-if="assessmentText" class="assessment-text" data-testid="quota-assessment">{{ assessmentText }}</p>
        <label class="create-field">
          <span>新名额试块编号</span>
          <input v-model="quotaForm.block_no" data-testid="quota-block-no" placeholder="如 K-P32-M2-04" />
        </label>
        <label class="create-field">
          <span>领取试验员</span>
          <input v-model="quotaForm.actor" data-testid="quota-actor" placeholder="如 试验员-冯领取" />
        </label>
        <button
          class="btn primary"
          data-testid="quota-claim-submit"
          type="button"
          :disabled="!cred || busyKey === 'quota-claim'"
          @click="claimQuota"
        >
          领取新的送检名额
        </button>
      </section>

      <section class="pi-panel entry-card" data-testid="concrete-supplement-entry">
        <h3>砼浇筑入口 · 施工员发起补送</h3>
        <p class="pi-hint">施工员凭欠件凭据发起补送；名额满时申请进入待领队列，不合格释放后可续领。</p>
        <label class="create-field">
          <span>补送试块编号</span>
          <input v-model="supplementForm.block_no" data-testid="supplement-block-no" placeholder="如 K-P32-M2-02" />
        </label>
        <label class="create-field">
          <span>送检人（两位送检人可分别操作）</span>
          <input v-model="supplementForm.sender" data-testid="supplement-sender" placeholder="如 送检员-李甲" />
        </label>
        <button
          class="btn primary"
          data-testid="supplement-submit"
          type="button"
          :disabled="!selectedId || busyKey === 'supplement'"
          @click="submitSupplement"
        >
          发起补送
        </button>
      </section>
    </div>

    <section class="pi-panel" data-testid="block-table-panel">
      <div class="pi-panel-head">
        <h3>试块送检登记与核销明细</h3>
        <span class="pi-hint">只有「合格已签发」且编号独立的当前配比组计入交付</span>
      </div>
      <div class="table-scroll">
        <table class="data-table pi-table">
          <thead>
            <tr>
              <th>试块编号</th>
              <th>浇筑编号</th>
              <th>配合比</th>
              <th>归属</th>
              <th>来源</th>
              <th>送检人</th>
              <th>状态</th>
              <th>报告编号</th>
              <th>签发时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="g in groupRows"
              :key="g.id"
              :data-testid="`block-row-${g.id}`"
              :data-status="g.status"
              :class="{ 'pi-row-superseded': g._kind === '历史配比' }"
            >
              <td class="pi-strong">{{ g.block_no }}</td>
              <td>{{ g.pour_no }}</td>
              <td>{{ g.mix_ratio }}</td>
              <td>
                <span class="pi-badge" :class="g._kind === '当前配比' ? 'badge-current' : 'badge-old'">{{ g._kind }}</span>
              </td>
              <td>{{ g.source }}</td>
              <td>{{ g.sender || '—' }}</td>
              <td>
                <span class="pi-badge" :class="statusBadgeClass(g.status)" data-testid="block-status">{{ g.status }}</span>
                <span v-if="g.result" class="pi-sub">结论：{{ g.result }}</span>
              </td>
              <td>{{ g.report_no || '—' }}</td>
              <td>{{ g.issued_at || g.received_at || '—' }}</td>
              <td class="row-actions pi-block-actions">
                <button
                  v-if="g.status === '已登记'"
                  class="link"
                  :data-testid="`receive-block-${g.id}`"
                  type="button"
                  :disabled="busyKey === `recv-${g.id}`"
                  @click="receiveBlock(g)"
                >
                  试验室接收
                </button>
                <template v-if="['已受理', '待签发'].includes(g.status)">
                  <button
                    class="link link-ok"
                    :data-testid="`issue-pass-block-${g.id}`"
                    type="button"
                    :disabled="busyKey === `issue-${g.id}`"
                    @click="issueBlock(g, '合格')"
                  >
                    签发合格
                  </button>
                  <button
                    class="link link-bad"
                    :data-testid="`issue-fail-block-${g.id}`"
                    type="button"
                    :disabled="busyKey === `issue-${g.id}`"
                    @click="issueBlock(g, '不合格')"
                  >
                    签发不合格
                  </button>
                </template>
                <span v-if="g.status === '合格已签发'" class="pi-done">✓ 已核销</span>
                <span v-if="g.status === '不合格已签发'" class="pi-released">名额已释放</span>
              </td>
            </tr>
            <tr v-if="!groupRows.length">
              <td colspan="10" class="empty-state">当前浇筑单还没有试块登记，可在上方「送检登记」办理首组。</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <div class="pi-bottom-grid">
      <section class="pi-panel" data-testid="revision-panel">
        <div class="pi-panel-head"><h3>方量/配合比更正记录</h3></div>
        <ul class="pi-timeline-list">
          <li v-for="rev in revisions" :key="rev.revision">
            <span class="pi-timeline-dot"></span>
            <div>
              <b>第 {{ rev.revision }} 版</b> · {{ rev.at }} · {{ rev.actor }}
              <div class="pi-sub">
                {{ rev.prev_volume != null ? `${rev.prev_volume}方/${rev.prev_mix} → ` : '原报 ' }}
                {{ rev.volume_text || rev.volume }} 方 / {{ rev.mix_ratio }}
                （要求 {{ rev.required_after ?? requiredFor(rev.volume) }} 组）
              </div>
              <div class="pi-sub">原因：{{ rev.reason }}</div>
            </div>
          </li>
          <li v-if="!revisions.length" class="empty-state">暂无更正记录。</li>
        </ul>
      </section>

      <section class="pi-panel" data-testid="event-log">
        <div class="pi-panel-head"><h3>本浇筑单操作流水</h3></div>
        <ul class="pi-timeline-list pi-event-list">
          <li v-for="ev in pourEvents" :key="ev.id">
            <span class="pi-timeline-dot" :class="`dot-${ev.kind}`"></span>
            <div>
              <span class="pi-event-time">{{ ev.at }}</span>
              <span class="pi-event-actor">{{ ev.actor || '系统' }}</span>
              <div>{{ ev.message }}</div>
            </div>
          </li>
          <li v-if="!pourEvents.length" class="empty-state">暂无流水。</li>
        </ul>
      </section>
    </div>

    <!-- 登记浇筑单弹窗 -->
    <div v-if="showCreate" class="modal-backdrop" data-testid="pour-create-modal" @click.self="showCreate = false">
      <form class="modal" @submit.prevent="submitCreatePour">
        <h3>登记浇筑单（生成欠件凭据）</h3>
        <label class="create-field">
          <span>浇筑编号 *（如 P32，同一编号更正挂同一单）</span>
          <input v-model="pourForm.pour_no" data-testid="pour-field-pour_no" required placeholder="P32" />
        </label>
        <label class="create-field">
          <span>浇筑部位</span>
          <input v-model="pourForm.location" data-testid="pour-field-location" placeholder="如 2#楼承台" />
        </label>
        <label class="create-field">
          <span>浇筑方量 *（数值，可带“方”）</span>
          <input v-model="pourForm.volume" data-testid="pour-field-volume" required placeholder="48 或 52方" />
        </label>
        <label class="create-field">
          <span>配合比编号 *</span>
          <input v-model="pourForm.mix_ratio" data-testid="pour-field-mix_ratio" required placeholder="M1、M2" />
        </label>
        <label class="create-field">
          <span>浇筑负责人</span>
          <input v-model="pourForm.owner" data-testid="pour-field-owner" placeholder="浇筑员-周工" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="pour-create-submit" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记并生成凭据' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 更正弹窗 -->
    <div v-if="showCorrect" class="modal-backdrop" data-testid="correct-modal" @click.self="showCorrect = false">
      <form class="modal" @submit.prevent="submitCorrect">
        <h3>更正 {{ cred?.pour_no }} 的方量 / 配合比</h3>
        <p class="pi-hint">更正后送检规则按当前方量与配合比重算；更正前同编号旧配比试块只出原结论，不再抵扣新交付。</p>
        <label class="create-field">
          <span>更正后浇筑方量</span>
          <input v-model="correctForm.volume" data-testid="correct-volume" placeholder="如 52" />
        </label>
        <label class="create-field">
          <span>更正后配合比编号</span>
          <input v-model="correctForm.mix_ratio" data-testid="correct-mix" placeholder="如 M2" />
        </label>
        <label class="create-field">
          <span>更正原因</span>
          <input v-model="correctForm.reason" data-testid="correct-reason" placeholder="实测方量更正 / 配合比调整" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCorrect = false">取消</button>
          <button class="btn primary" data-testid="correct-submit" type="submit" :disabled="busyKey === 'correct'">
            提交更正并重算名额
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'

import { piApi } from '@/api/pour-inspection'

const route = useRoute()
const overview = ref<any>(null)
const detail = ref<any>(null)
const selectedId = ref<number | null>(null)
const busyKey = ref('')
const message = ref<{ kind: 'ok' | 'error' | 'info'; text: string } | null>(null)

const checkVolume = ref('')
const ruleInfo = ref<any>(null)
const assessmentText = ref('')

const showCreate = ref(false)
const creating = ref(false)
const pourForm = ref({ pour_no: '', location: '', volume: '', mix_ratio: 'M2', owner: '' })

const showCorrect = ref(false)
const correctForm = ref({ volume: '', mix_ratio: '', reason: '' })

const regForm = ref({ block_no: '', mix_ratio: '', sender: '' })
const quotaForm = ref({ block_no: '', actor: '' })
const supplementForm = ref({ block_no: '', sender: '' })

const pours = computed<any[]>(() => overview.value?.pours ?? [])
const stats = computed<Record<string, number>>(() => overview.value?.stats ?? {})
const cred = computed<any | null>(() => detail.value?.credential ?? null)
const revisions = computed<any[]>(() => detail.value?.pour?.revisions ?? [])
const pourEvents = computed<any[]>(() => detail.value?.events ?? [])
const groupRows = computed<any[]>(() => {
  const c = cred.value
  if (!c) return []
  const current = (c.groups ?? []).map((g: any) => ({ ...g, _kind: '当前配比' }))
  const old = (c.superseded_groups ?? []).map((g: any) => ({ ...g, _kind: '历史配比' }))
  return [...current, ...old]
})
const ruleResultText = computed(() => {
  if (!ruleInfo.value) return '输入方量后核对，例如 49 → 1 组、50 → 2 组'
  if (ruleInfo.value.error) return `无法识别：${ruleInfo.value.error}`
  return `${ruleInfo.value.volume_text} 方 → 需 ${ruleInfo.value.required_groups} 组（${ruleInfo.value.rule_text}）`
})

function showMessage(kind: 'ok' | 'error' | 'info', text: string) {
  message.value = { kind, text }
}

async function refresh(selectId?: number | null) {
  const data = await piApi.overview()
  overview.value = data
  const target = selectId ?? selectedId.value ?? data.pours?.[0]?.pour_id ?? null
  selectedId.value = target
  if (target != null) {
    try {
      detail.value = await piApi.pourDetail(Number(target))
    } catch {
      detail.value = null
    }
  } else {
    detail.value = null
  }
}

async function selectPour(p: any) {
  await refresh(p.pour_id)
  assessmentText.value = ''
}

/** 统一动作包装：业务信封 ok:false 走错误提示，HTTP 异常由调用链捕获。 */
async function runAction(key: string, fn: () => Promise<any>, successText?: string) {
  if (busyKey.value) return
  busyKey.value = key
  try {
    const result = await fn()
    if (result && result.ok === false) {
      showMessage('error', result.message || '操作未通过当前规则核对')
    } else {
      showMessage('ok', successText || result?.message || '操作已完成')
    }
    await refresh()
    return result
  } catch (error) {
    showMessage('error', error instanceof Error ? error.message : '操作失败')
  } finally {
    busyKey.value = ''
  }
}

function statusBadgeClass(status: string): string {
  if (status === '合格已签发') return 'badge-ok'
  if (status === '不合格已签发') return 'badge-bad'
  if (status === '已作废') return 'badge-old'
  return 'badge-live'
}

function requiredFor(volume: number): number {
  return Number(volume) >= 50 ? 2 : 1
}

async function runRuleCheck(value?: string) {
  const volume = (value ?? checkVolume.value).trim()
  if (!volume) {
    ruleInfo.value = null
    return
  }
  try {
    ruleInfo.value = await piApi.rule(volume)
  } catch (error) {
    ruleInfo.value = { error: error instanceof Error ? error.message : '方量无法识别' }
  }
}

function quickRule(volume: number) {
  checkVolume.value = String(volume)
  void runRuleCheck(String(volume))
}

function openCreatePour() {
  pourForm.value = { pour_no: '', location: '', volume: '', mix_ratio: 'M2', owner: '' }
  showCreate.value = true
}

async function submitCreatePour() {
  creating.value = true
  try {
    const result = await piApi.createPour({ ...pourForm.value })
    showMessage('ok', result.message || '浇筑单已登记')
    showCreate.value = false
    await refresh(result.pour.id)
  } catch (error) {
    showMessage('error', error instanceof Error ? error.message : '登记失败')
  } finally {
    creating.value = false
  }
}

function openCorrect() {
  if (!cred.value) return
  correctForm.value = {
    volume: cred.value.volume_text ?? String(cred.value.volume),
    mix_ratio: cred.value.mix_ratio,
    reason: '',
  }
  showCorrect.value = true
}

async function submitCorrect() {
  if (selectedId.value == null) return
  busyKey.value = 'correct'
  try {
    const payload: Record<string, string> = {}
    if (correctForm.value.volume.trim()) payload.volume = correctForm.value.volume.trim()
    if (correctForm.value.mix_ratio.trim()) payload.mix_ratio = correctForm.value.mix_ratio.trim()
    if (correctForm.value.reason.trim()) payload.reason = correctForm.value.reason.trim()
    const result = await piApi.correctPour(selectedId.value, payload)
    showMessage('ok', result.message || '更正已提交')
    showCorrect.value = false
    await refresh(selectedId.value)
  } catch (error) {
    showMessage('error', error instanceof Error ? error.message : '更正失败')
  } finally {
    busyKey.value = ''
  }
}

async function registerBlock() {
  if (selectedId.value == null) return
  await runAction('reg-block', () =>
    piApi.createBlock({
      pour_id: selectedId.value,
      block_no: regForm.value.block_no.trim(),
      mix_ratio: regForm.value.mix_ratio.trim() || cred.value?.mix_ratio || '',
      sender: regForm.value.sender.trim() || '送检员',
      source: '送检登记',
    }),
  )
  regForm.value.block_no = ''
}

async function assessQuota() {
  if (!cred.value) return
  try {
    const result = await piApi.assessQuota({ pour_no: cred.value.pour_no })
    assessmentText.value = result.assessment
    showMessage('info', '已按当前方量与配合比完成名额核对')
  } catch (error) {
    showMessage('error', error instanceof Error ? error.message : '名额核对失败')
  }
}

async function claimQuota() {
  if (!cred.value) return
  await runAction('quota-claim', () =>
    piApi.claimQuota({
      pour_no: cred.value.pour_no,
      block_no: quotaForm.value.block_no.trim(),
      actor: quotaForm.value.actor.trim() || '试验员',
    }),
  )
  quotaForm.value.block_no = ''
}

async function submitSupplement() {
  if (selectedId.value == null) return
  await runAction('supplement', () =>
    piApi.supplement(selectedId.value as number, {
      block_no: supplementForm.value.block_no.trim(),
      sender: supplementForm.value.sender.trim() || '送检员',
    }),
  )
  supplementForm.value.block_no = ''
}

async function receiveBlock(g: any) {
  await runAction(`recv-${g.id}`, () => piApi.receiveBlock(g.id))
}

async function issueBlock(g: any, result: '合格' | '不合格') {
  await runAction(`issue-${g.id}`, () =>
    piApi.issueBlock(g.id, { result, actor: '试验室签发员' }),
  )
}

async function claimRequest(r: any) {
  await runAction(`claim-${r.id}`, () => piApi.claimRequest(r.id, {}))
}

async function deliver() {
  if (selectedId.value == null) return
  await runAction('deliver', () => piApi.deliver(selectedId.value as number, '施工员交接'))
}

onMounted(() => {
  const queryId = Number(route.query.pour)
  void refresh(Number.isFinite(queryId) && queryId > 0 ? queryId : undefined)
})
</script>

<style scoped>
.pi-page { --pi-green: #175849; --pi-red: #b42318; --pi-amber: #b54708; --pi-blue: #1f6feb; }
.rule-banner { background: #fff; border: 1px solid var(--border, #cfdbd5); border-radius: 10px; padding: 14px 16px; margin: 14px 0; }
.rule-chips { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }
.rule-chip { background: #e6ede7; color: #344e40; border-radius: 999px; padding: 4px 12px; font-size: 12.5px; }
.rule-chip b { color: #173c32; }
.rule-check { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; font-size: 13px; }
.rule-check label { color: var(--muted, #50665e); }
.rule-check input { min-width: 150px; border: 1px solid #9eafa4; border-radius: 6px; padding: 8px; font: inherit; }
.rule-result { font-weight: 600; color: #173c32; }
.rule-error { color: var(--pi-red); }
.pi-message { display: flex; justify-content: space-between; align-items: center; gap: 12px; border-radius: 8px; padding: 10px 14px; margin: 10px 0; font-size: 13.5px; border: 1px solid; }
.pi-message-ok { background: #ecfdf3; border-color: #abefc6; color: #067647; }
.pi-message-error { background: #fef3f2; border-color: #fecdca; color: #b42318; }
.pi-message-info { background: #eff8ff; border-color: #b2ddff; color: #175cd3; }
.pi-message-close { border: none; background: none; font-size: 18px; cursor: pointer; color: inherit; line-height: 1; }
.pi-stats { margin-bottom: 14px; }
.pi-layout { display: grid; grid-template-columns: minmax(0, 5fr) minmax(0, 7fr); gap: 14px; align-items: start; }
.pi-panel { background: #fff; border: 1px solid var(--border, #cfdbd5); border-radius: 10px; padding: 14px 16px; margin-bottom: 14px; }
.pi-layout .pi-panel { margin-bottom: 0; }
.pi-panel-head { display: flex; justify-content: space-between; align-items: baseline; gap: 10px; margin-bottom: 10px; flex-wrap: wrap; }
.pi-panel-head h3 { margin: 0; font-size: 16px; color: #192e27; }
.pi-hint { color: var(--muted, #50665e); font-size: 12px; margin: 4px 0 8px; }
.pi-table th { font-size: 12px; }
.pi-table td { font-size: 12.5px; vertical-align: top; }
.pi-strong { font-weight: 700; white-space: nowrap; }
.pi-sub { color: var(--muted, #50665e); font-size: 11.5px; }
.pi-ok { color: #067647; font-weight: 700; }
.pi-live { color: #175cd3; font-weight: 700; }
.pi-missing { color: #b42318; font-weight: 700; }
.pi-row-selected { background: #f0f7f2; }
.pi-row-superseded { background: #faf7f0; color: #6b5b3e; }
.pi-badge { display: inline-block; border-radius: 999px; padding: 2px 10px; font-size: 11.5px; white-space: nowrap; border: 1px solid transparent; }
.badge-ok { background: #ecfdf3; color: #067647; border-color: #abefc6; }
.badge-bad { background: #fef3f2; color: #b42318; border-color: #fecdca; }
.badge-live { background: #eff8ff; color: #175cd3; border-color: #b2ddff; }
.badge-wait { background: #f4f3ff; color: #5925dc; border-color: #d9d6fe; }
.badge-ready { background: #e6ede7; color: #173c32; border-color: #9fc3b0; margin-left: 4px; }
.badge-current { background: #e6ede7; color: #173c32; }
.badge-old { background: #f5f0e6; color: #8a6d3b; }
.cred-no { font-family: 'IBM Plex Mono', monospace; font-size: 13px; background: #173c32; color: #dce9cc; border-radius: 6px; padding: 2px 8px; margin-left: 6px; }
.cred-meta { display: flex; flex-wrap: wrap; gap: 6px 18px; font-size: 12.5px; color: #344e40; margin-bottom: 12px; }
.cred-metrics { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin-bottom: 12px; }
.cred-metric { border: 1px solid var(--border, #cfdbd5); border-radius: 8px; padding: 8px 10px; background: #fafbfc; display: flex; flex-direction: column; gap: 2px; }
.cred-metric span { font-size: 11.5px; color: var(--muted, #50665e); }
.cred-metric strong { font-size: 19px; font-family: 'IBM Plex Mono', monospace; }
.metric-ok { border-color: #abefc6; background: #f6fef9; }
.metric-ok strong { color: #067647; }
.metric-live { border-color: #b2ddff; background: #f8fbff; }
.metric-live strong { color: #175cd3; }
.metric-bad { border-color: #fecdca; background: #fff7f6; }
.metric-bad strong { color: #b42318; }
.metric-warn { border-color: #fedf89; background: #fffcF5; }
.metric-warn strong { color: #b54708; }
.metric-missing { border-color: #fecdca; background: #fff7f6; }
.metric-missing strong { color: #b42318; }
.gate-list { list-style: none; margin: 0 0 10px; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.gate-list li { font-size: 12.5px; line-height: 1.5; border-radius: 6px; padding: 7px 10px; }
.gate-block li { background: #fef3f2; color: #b42318; border: 1px solid #fecdca; }
.gate-notice li { background: #f8f6f0; color: #6b5b3e; border: 1px solid #e7ddc8; }
.cred-actions { display: flex; gap: 10px; flex-wrap: wrap; margin: 12px 0; }
.waiting-box { border-top: 1px dashed var(--border, #cfdbd5); padding-top: 10px; }
.waiting-box h4 { margin: 0 0 8px; font-size: 13.5px; color: #5925dc; }
.pi-entry-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; margin-bottom: 14px; }
.entry-card h3 { margin: 0 0 6px; font-size: 15px; }
.entry-card .create-field { margin-bottom: 8px; }
.entry-card input { width: 100%; }
.assessment-text { background: #eff8ff; border: 1px solid #b2ddff; color: #175cd3; border-radius: 8px; padding: 8px 10px; font-size: 12.5px; line-height: 1.6; margin: 8px 0; }
.pi-block-actions { gap: 4px 10px; align-items: center; }
.link-ok { color: #067647; }
.link-bad { color: #b42318; }
.pi-done { color: #067647; font-size: 12px; white-space: nowrap; }
.pi-released { color: #b54708; font-size: 12px; white-space: nowrap; }
.pi-bottom-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
.pi-bottom-grid .pi-panel { margin-bottom: 0; }
.pi-timeline-list { list-style: none; margin: 0; padding: 0; max-height: 320px; overflow-y: auto; }
.pi-timeline-list li { position: relative; display: flex; gap: 10px; padding: 0 0 14px 6px; font-size: 12.5px; line-height: 1.6; }
.pi-timeline-dot { flex: 0 0 auto; width: 10px; height: 10px; border-radius: 50%; background: #708c70; margin-top: 5px; }
.dot-block_issued_pass { background: #22c55e; }
.dot-block_issued_fail { background: #ef4444; }
.dot-pour_corrected { background: #f59e0b; }
.dot-pour_delivered { background: #1f6feb; }
.dot-report_resubmitted { background: #94a3b8; }
.pi-event-time { color: var(--muted, #50665e); font-family: 'IBM Plex Mono', monospace; font-size: 11.5px; margin-right: 8px; }
.pi-event-actor { color: #344e40; font-weight: 700; margin-right: 6px; }
@media (max-width: 1100px) {
  .pi-layout, .pi-bottom-grid { grid-template-columns: 1fr; }
  .pi-entry-grid { grid-template-columns: 1fr; }
  .cred-metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
</style>
