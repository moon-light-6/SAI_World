"""수직사회 고정 주민·모델 배정. 공급자와 모델을 별도로 기록한다."""
LEADER_MODELS = {
    'gpt-6-luna': 'openai',
    'claude-haiku-5-5': 'anthropic',
    'gemini-3.1-flash-lite': 'google',
    'deepseek-flash': 'deepseek',
}
FIXED_LEADER = 'A'
FIXED_CHIEFS = {'berry': 'B', 'fish': 'C', 'water': 'D', 'materials': 'E'}
CHIEF_MODELS = dict(zip('BCDE', LEADER_MODELS))                 # 기본 반장(B~E)의 모델
DEPT_MODELS = dict(zip(FIXED_CHIEFS, LEADER_MODELS))            # 부서별 반장 모델: 누가 맡든 부서가 모델을 정한다
WORKER_MODEL = 'gpt-6-luna'


def fixed_assignment(ids, leader_model, chiefs=None):
    """리더 A·반장·일꾼 모델 배정. 반장은 사용자가 고를 수 있고(기본 B~E), 반장 모델은 맡은 부서가 정한다."""
    chiefs = dict(chiefs or FIXED_CHIEFS)
    if leader_model not in LEADER_MODELS:
        raise ValueError('리더 모델은 지정된 GPT·Claude·Gemini·DeepSeek 네 모델 중에서 선택하십시오')
    if len(ids) < 5 or FIXED_LEADER not in ids or not set(chiefs.values()).issubset(ids):
        raise ValueError('고정 구성에는 리더 A가 있어야 하고 지정한 반장이 모두 참여 주민이어야 합니다')
    chief_model = {aid: DEPT_MODELS[dept] for dept, aid in chiefs.items()}
    result = {}
    for index, aid in enumerate(ids):
        model = leader_model if aid == FIXED_LEADER else chief_model.get(aid, WORKER_MODEL)
        result[aid] = {'slot': chr(65+index), 'provider': LEADER_MODELS[model], 'model': model, 'spec': model}
    return result
