'''모의 환자 정보 조회'''

from src.firebase_client import get_db

# DB에 환자 존재 확인
def patient_exists(patient_id: str) -> bool:
    db = get_db()
    document = db.collection("patients").document(patient_id).get()

    return document.exists


# 환자 1명 조회, 없으면 None
def get_patient(patient_id: str) -> dict | None:
    db = get_db()
    document = db.collection("patients").document(patient_id).get()

    if not document.exists:
        return None

    return {"patient_id": document.id, **document.to_dict()}


# 환자 여러 명을 한 번의 요청으로 조회 → {환자번호: 환자 정보}, 없는 환자는 결과에서 빠짐
# 사용처: services/case.py 검사 목록에 환자 정보 붙이기 (검사마다 하나씩 읽지 않도록)
def get_patients(patient_ids) -> dict[str, dict]:
    # 빈 값·중복·문서 경로로 쓸 수 없는 값("/" 포함)은 빼고 조회
    ids = {pid.strip() for pid in patient_ids if isinstance(pid, str) and pid.strip() and "/" not in pid}
    if not ids:
        return {}

    db = get_db()
    references = [db.collection("patients").document(pid) for pid in sorted(ids)]

    return {
        document.id: {"patient_id": document.id, **document.to_dict()}
        for document in db.get_all(references)
        if document.exists
    }
