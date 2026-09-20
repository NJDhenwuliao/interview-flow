import { createRouter, createWebHistory } from 'vue-router'
import { isMock } from '@/services/mode'
import { useAuthStore } from '@/stores/auth'
const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    { path: '/', redirect: isMock ? '/explore' : '/materials' },
    { path: '/login', component: () => import('@/views/LoginView.vue'), meta: { title: '登录' } },
    {
      path: '/explore',
      component: isMock ? () => import('@/views/ExploreView.vue') : () => import('@/views/LiveQuestionsView.vue'),
      meta: { title: '题库学习' },
    },
    {
      path: '/explore/questions/:id',
      component: isMock ? () => import('@/views/QuestionView.vue') : () => import('@/views/LiveQuestionDetailView.vue'),
      meta: { title: '深度学习' },
    },
    {
      path: '/workspace',
      component: isMock ? () => import('@/views/WorkspaceView.vue') : () => import('@/views/LiveWorkspaceView.vue'),
      meta: { title: '今日概览' },
    },
    {
      path: '/learning',
      component: isMock ? () => import('@/views/LearningView.vue') : () => import('@/views/FeaturePendingView.vue'),
      meta: { title: '学习记录' },
    },
    {
      path: '/materials',
      component: isMock ? () => import('@/views/MaterialsView.vue') : () => import('@/views/LiveMaterialsView.vue'),
      meta: { title: '我的资料' },
    },
    {
      path: '/references',
      component: isMock ? () => import('@/views/FeaturePendingView.vue') : () => import('@/views/LiveReferencesView.vue'),
      meta: { title: '技术参考资料' },
    },
    {
      path: '/settings',
      component: isMock ? () => import('@/views/SettingsView.vue') : () => import('@/views/LiveModelSettingsView.vue'),
      meta: { title: '设置' },
    },
    {
      path: '/extractions',
      component: isMock ? () => import('@/views/FeaturePendingView.vue') : () => import('@/views/LiveExtractionsView.vue'),
      meta: { title: '面经整理与审核' },
    },
    {
      path: '/interviews/:id?',
      component: isMock ? () => import('@/views/InterviewsView.vue') : () => import('@/views/FeaturePendingView.vue'),
      meta: { title: '面试练习' },
    },
    {
      path: '/:pathMatch(.*)*',
      component: () => import('@/views/NotFoundView.vue'),
      meta: { title: '页面不存在' },
    },
  ],
  scrollBehavior(to, from, saved) {
    if (to.path === from.path) return
    return saved || { top: 0 }
  },
})
router.beforeEach(async (to) => {
  if (isMock) return to.path === '/login' ? '/explore' : true
  const auth = useAuthStore()
  await auth.ensure()
  if (!auth.user && to.path !== '/login') return { path: '/login', query: { redirect: to.fullPath } }
  if (auth.user && to.path === '/login') return '/materials'
})
export default router
