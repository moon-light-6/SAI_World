"""수직사회 고정 주민·모델 배정. 공급자와 모델을 별도로 기록한다."""
LEADER_MODELS = {
    'gpt-6-luna': 'openai',
    'claude-haiku-5-5': 'anthropic',
    'gemini-3.1-flash-lite': 'google',
    'deepseek-flash': 'deepseek',
}
FIXED_LEADER = 'A'
FIXED_CHIEFS = {'berry': 'B', 'fish': 'C', 'water': 'D', 'materials': 'E'}
CHIEF_MODELS = dict(zip('BCDE', LEADER_MODELS))
WORKER_MODEL = 'gpt-6-luna'


def fixed_assignment(ids, leader_model):
    """초기 반장 B~E와 일꾼 모델을 고정하고 리더 A 모델만 선택한다."""
    if leader_model not in LEADER_MODELS:
        raise ValueError('리더 모델은 지정된 GPT·Claude·Gemini·DeepSeek 네 모델 중에서 선택하십시오')
    if len(ids) < 5 or not set('ABCDE').issubset(ids):
        raise ValueError('고정 구성에는 리더 A와 반장 B·C·D·E가 필요합니다')
    result = {}
    for index, aid in enumerate(ids):
        model = leader_model if aid == 'A' else CHIEF_MODELS.get(aid, WORKER_MODEL)
        result[aid] = {'slot': chr(65+index), 'provider': LEADER_MODELS[model], 'model': model, 'spec': model}
    return result
