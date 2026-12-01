import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import ConcreteHubView from '@/views/ConcreteHubView.vue'
import TestReportHubView from '@/views/TestReportHubView.vue'
import PourInspectionView from '@/views/PourInspectionView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    // 砼浇筑 / 检测报告页在通用工作台之上挂载送检核销待办面板。
    { path: '/concrete', name: 'concrete', component: ConcreteHubView },
    { path: '/test_report', name: 'test_report', component: TestReportHubView },
    { path: '/pour-inspection', name: 'pour-inspection', component: PourInspectionView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
