<template>
  <router-view :key="$route.params.templateId" />
</template>
<script>
  export default {
    name: 'LayoutContent',
  };
</script>
