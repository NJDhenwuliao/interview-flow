const messages: Record<string, string> = {
  MODEL_OUTPUT_TRUNCATED: '模型达到输出上限，内容未能完整返回。可以主动重新生成；也可在模型设置中改用支持更长输出的模型。',
  MODEL_OUTCOME_UNKNOWN: '模型连接中断、请求超时或任务执行中断，未能确认结果。上次请求可能已计费。',
  MODEL_RESPONSE_TIMEOUT: '模型生成超过等待时间，未能完整返回。',
  MODEL_RESPONSE_LIMIT: '模型响应超过大小或时间限制，未能完整返回。',
  MODEL_AUTH_FAILED: '模型服务拒绝了请求，请检查密钥、额度和模型权限。',
  MODEL_RATE_LIMITED: '模型服务请求过于频繁，请稍后再试。',
  MODEL_REQUEST_FAILED: '模型服务未能处理请求，请检查服务地址、模型权限或额度。',
  COACHING_INVALID_RESPONSE: '模型回复未通过动作、来源或证据检查。',
  COACHING_INVALID_JSON: '模型没有返回完整的结构化结果。',
  COACHING_INVALID_FIELDS: '模型返回的字段不符合本次任务要求。',
  COACHING_INVALID_ACTION: '模型提出的下一步不适用于当前面试阶段，已阻止发布。',
  COACHING_INVALID_SOURCE: '模型引用了本次可用题库以外的题目，已阻止发布。',
  COACHING_REPEATED_QUESTION: '模型重复了已经问过的问题，已阻止发布。',
  COACHING_INVALID_EVIDENCE: '评价中的引用未能与本场回答原文对应，已阻止发布。',
  COACHING_AMBIGUOUS_EVIDENCE: '评价引用的原话重复出现，暂时无法准确定位。',
  INPUT_CHANGED: '模型配置或个人上下文已变化，需要按当前配置重新生成。',
}
export function mockFailure(code: string | null | undefined) {
  return messages[code || ''] || '本次生成未完成，已提交的回答仍然保留。'
}
