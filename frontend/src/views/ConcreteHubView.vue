<template>
  <div class="hub-page" data-testid="concrete-hub">
    <ReconcilePanel />
    <WorkbenchView module-key="concrete" />
  </div>
</template>

<script setup lang="ts">
import ReconcilePanel from '@/components/ReconcilePanel.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
</script>
