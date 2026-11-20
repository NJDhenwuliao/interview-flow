import { createRouter, createWebHistory, isNavigationFailure, NavigationFailureType } from 'vue-router'
import { isMock } from '@/services/mode'
import { useAuthStore } from '@/stores/auth'
import { useModelSettingsStore } from '@/stores/modelSettings'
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
      component: isMock ? () => import('@/views/LearningView.vue') : () => import('@/views/LiveLearningView.vue'),
      meta: { title: '学习中心' },
    },
    { path: '/learning/reviews/:attemptId', component: isMock ? () => import('@/views/LearningView.vue') : () => import('@/views/LiveReviewView.vue'), meta: { title: '回忆与复习' } },
    { path: '/learning/practice', component: isMock ? () => import('@/views/LearningView.vue') : () => import('@/views/LivePracticeView.vue'), meta: { title: '专项补练' } },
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
      // Compatibility entry: the guard below opens the modal on a business page.
      component: { render: () => null },
      meta: { title: '设置' },
    },
    {
      path: '/extractions',
      component: isMock ? () => import('@/views/FeaturePendingView.vue') : () => import('@/views/LiveExtractionsView.vue'),
      meta: { title: '面经整理与审核' },
    },
    {
      path: '/training', alias: '/interviews',
      component: isMock ? () => import('@/views/InterviewsView.vue') : () => import('@/views/LiveInterviewsView.vue'),
      meta: { title: '题库训练' },
    },
    { path: '/training/new', alias: '/interviews/new', component: isMock ? () => import('@/views/InterviewsView.vue') : () => import('@/views/LiveInterviewSetupView.vue'), meta: { title: '创建训练' } },
    { path: '/training/:id/report', alias: '/interviews/:id/report', component: isMock ? () => import('@/views/InterviewsView.vue') : () => import('@/views/LiveInterviewReportView.vue'), meta: { title: '训练复盘' } },
    { path: '/training/:id', alias: '/interviews/:id', component: isMock ? () => import('@/views/InterviewsView.vue') : () => import('@/views/LiveInterviewSessionView.vue'), meta: { title: '训练会话' } },
    { path: '/mock-interviews', component: () => import('@/views/LiveMockInterviewsView.vue'), meta: { title: '模拟面试' } },
    { path: '/mock-interviews/:id', component: () => import('@/views/LiveMockInterviewSessionView.vue'), meta: { title: '模拟面试会话' } },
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
let pendingSettings = false
router.beforeEach(async (to, from) => {
  if (isMock) {
    if (to.path === '/login') return '/explore'
  } else {
    const auth = useAuthStore()
    await auth.ensure()
    if (!auth.user && to.path !== '/login') return { path: '/login', query: { redirect: to.fullPath } }
    if (auth.user && to.path === '/login') return '/materials'
  }
  // Preserve bookmarks and old links while keeping the business page underneath.
  if (to.path === '/settings') {
    pendingSettings = true
    return from.matched.length && !['/login', '/settings'].includes(from.path)
      ? from.fullPath : isMock ? '/explore' : '/materials'
  }
})
router.afterEach((_to, _from, failure) => {
  if (!pendingSettings) return
  pendingSettings = false
  // Opening before the redirect finishes would let the modal's busy guard block it.
  if (!failure || isNavigationFailure(failure, NavigationFailureType.duplicated)) {
    useModelSettingsStore().show()
  }
})
export default router
