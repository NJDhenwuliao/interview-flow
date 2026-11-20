"""Soft, coverage-aware priorities; no fixed number of questions per topic."""

def pacing(messages, turn_count, remaining_seconds):
    assistant = [m for m in messages if m['role'] == 'assistant']
    areas = [m.get('area', 'project') for m in assistant]
    foundation = sum(x == 'foundation' for x in areas)
    since = 0
    for area in reversed(areas):
        if area == 'foundation':break
        since += 1
    if remaining_seconds < 90 and turn_count >= 4:
        prefer = 'candidate'
    elif (turn_count >= 2 and foundation == 0) or since >= 4:
        prefer = 'foundation'
    else:
        prefer = 'adaptive'
    return {'preferred_area': prefer, 'foundation_questions': foundation,
            'questions_since_foundation': since,
            'policy': '亮点和未解释清楚的机制值得追问；普通已清楚问题可直接跳过。没有固定每段题数。基础题从技术栈原文与岗位选，按掌握程度调整。'}
