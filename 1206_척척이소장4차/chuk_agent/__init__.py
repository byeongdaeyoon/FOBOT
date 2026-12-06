"""척척이소장 4차 (4-A 뼈대) — 목적만 말하면 스스로 끝내는 자율 업무 비서.

모듈
- paths      : C:\\AI팀 폴더 지도
- config     : 권한.json · 한도.json · 도구.json · 빠른명령.json
- guard      : 15·22 권한·보안 (폴더, 민감정보, 도구 등급, 인젝션 격리, 감사 기록)
- checkpoint : 12 중단·재개
- memory     : 04 장기 기억 (G4 오염 방지)
- usage      : 21 사용량 계기판
- brain      : Claude Code CLI 호출 (G2 백오프·한도 대기)
- planner    : 01 계획 엔진
- nlu        : 02 자연어 접수 (빠른 길)
- local_tools: 척척이소장 전용 도구 (G5 변경 이력·되돌리기)
- engine     : 작업 실행기
"""
__version__ = "4A-1206"
