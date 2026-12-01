<template>
  <div class="hub-page" data-testid="test-report-hub">
    <ReconcilePanel />
    <WorkbenchView module-key="test_report" />
  </div>
</template>

<script setup lang="ts">
import ReconcilePanel from '@/components/ReconcilePanel.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
</script>
