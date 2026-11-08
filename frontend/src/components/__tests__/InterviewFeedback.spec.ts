import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import InterviewFeedback from '../InterviewFeedback.vue'
import type { TrainingEvaluation } from '@/services/interviewApi'

const evaluation: TrainingEvaluation = {
  id: 'e', score_scale: 10, overall_score: 7.5, overall_rationale: '主要概念正确，缺少具体场景。', limitations: '',
  assessments: [{ id: 'a', dimension: 'correctness', state: 'scored', score: 8, score_scale: 10,
    basis: 'model_knowledge', rationale: '核心结论正确。', uncertainty: 'medium' }],
  shortcomings: [{ issue: '没有解释自调用', why: '绕开代理会使增强失效。', improvement: '补充调用经过代理这一条件。' }],
  improved_answer: '## 改进表达\n代理只拦截**经过代理对象**的调用。\n\n```java\nproxy.run();\n```',
}
describe('training coaching feedback', () => {
  it('shows ten-point overall score, concrete gaps and an editable-learning answer', () => {
    const w = mount(InterviewFeedback, { props: { assessments: evaluation.assessments, evaluation } })
    expect(w.text()).toContain('7.5 / 10')
    expect(w.text()).toContain('8 / 10')
    expect(w.text()).toContain('依据模型知识')
    expect(w.find('[aria-label="具体不足与改进"]').text()).toContain('补充调用经过代理')
    expect(w.find('.improved-answer .bold').text()).toBe('经过代理对象')
    expect(w.find('pre code').text()).toContain('proxy.run()')
  })
  it('keeps historical scores on their original scale', () => {
    const w = mount(InterviewFeedback, { props: { assessments: [{ ...evaluation.assessments[0]!, score: 3, score_scale: 4, basis: 'legacy' }] } })
    expect(w.text()).toContain('3 / 4')
    expect(w.find('.overall-feedback').exists()).toBe(false)
    expect(w.find('.improved-answer').exists()).toBe(false)
  })
  it('does not invent missing coaching for a high-scoring answer', () => {
    const high = { ...evaluation, overall_score: 8, shortcomings: [], improved_answer: '' }
    const w = mount(InterviewFeedback, { props: { assessments: high.assessments, evaluation: high } })
    expect(w.text()).toContain('8 / 10')
    expect(w.find('.coaching-feedback').exists()).toBe(false)
  })
})
