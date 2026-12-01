'''services/case.py 케이스 서비스 테스트 (Firestore 없이 실행)'''
import unittest
from unittest.mock import patch

from src.exception import NotFoundError, ValidationError
from src.services import case as case_service


UID = "uid-reviewer"
CASES = {
    "case-a": {"case_id": "case-a", "patient_id": "patient001", "department_id": "dept001", "status": "미배정"},
    "case-b": {"case_id": "case-b", "patient_id": "patient001", "department_id": "dept001", "status": "미배정"},
    # 참조 대상이 DB에 없는 케이스
    "case-broken": {"case_id": "case-broken", "patient_id": "patient-x", "department_id": "dept-x"},
    # 참조 ID 자체가 없는 케이스
    "case-no-ref": {"case_id": "case-no-ref"},
}
PATIENTS = {"patient001": {"patient_id": "patient001", "name": "모의환자"}}
DEPARTMENTS = {"dept001": {"department_id": "dept001", "name": "영상의학과"}}


def fake_require_case_read(uid):
    if not uid or uid != UID:
        raise PermissionError("권한 없음")
    return {"role": "reviewer"}


@patch.object(case_service, "require_case_read", side_effect=fake_require_case_read)
class GetCaseListTest(unittest.TestCase):
    '''CASE-02 케이스 목록 조회'''

    @patch.object(case_service, "list_cases", return_value=list(CASES.values()))
    def test_returns_cases(self, list_cases, _):
        result = case_service.get_case_list(UID, limit=10)
        self.assertEqual(len(result), len(CASES))
        list_cases.assert_called_once_with(10)

    @patch.object(case_service, "list_cases", return_value=[])
    def test_empty_result_is_empty_list(self, _list_cases, _):
        self.assertEqual(case_service.get_case_list(UID), [])

    @patch.object(case_service, "list_cases")
    def test_invalid_limit_is_rejected(self, list_cases, _):
        for limit in [0, -1]:
            with self.subTest(limit=limit):
                with self.assertRaises(ValidationError):
                    case_service.get_case_list(UID, limit=limit)
        list_cases.assert_not_called()

    @patch.object(case_service, "list_cases")
    def test_unauthorized_user_gets_no_data(self, list_cases, _):
        with self.assertRaises(PermissionError):
            case_service.get_case_list("uid-unknown")
        list_cases.assert_not_called()


class GetCaseDetailTest(unittest.TestCase):
    '''CASE-03 케이스 상세 조회'''

    def setUp(self):
        def start(name, **kwargs):
            patcher = patch.object(case_service, name, **kwargs)
            self.addCleanup(patcher.stop)
            return patcher.start()

        start("require_case_read", side_effect=fake_require_case_read)
        self.get_case = start("get_case", side_effect=CASES.get)
        self.get_patient = start("get_patient", side_effect=PATIENTS.get)
        self.get_department = start("get_department", side_effect=DEPARTMENTS.get)

    def test_returns_case(self):
        result = case_service.get_case_detail(UID, "case-a")
        self.assertEqual(result["case_id"], "case-a")

    def test_case_id_whitespace_is_stripped(self):
        case_service.get_case_detail(UID, "  case-b  ")
        self.get_case.assert_called_once_with("case-b")

    def test_missing_case_raises_not_found_error(self):
        with self.assertRaises(NotFoundError):
            case_service.get_case_detail(UID, "case-zzz")

    def test_empty_case_id_is_rejected(self):
        for case_id in ["", "   ", None]:
            with self.subTest(case_id=case_id):
                with self.assertRaises(ValidationError):
                    case_service.get_case_detail(UID, case_id)
        self.get_case.assert_not_called()

    def test_unauthorized_user_gets_no_data(self):
        with self.assertRaises(PermissionError):
            case_service.get_case_detail("uid-unknown", "case-a")
        self.get_case.assert_not_called()
        self.get_patient.assert_not_called()
        self.get_department.assert_not_called()

    # ② 환자·진료과 정보 연결
    def test_includes_patient_and_department(self):
        result = case_service.get_case_detail(UID, "case-a")
        self.assertEqual(result["patient"]["name"], "모의환자")
        self.assertEqual(result["department"]["name"], "영상의학과")
        self.get_patient.assert_called_once_with("patient001")
        self.get_department.assert_called_once_with("dept001")

    def test_missing_reference_is_none(self):
        # 케이스는 있지만 참조 대상 문서가 없으면 None (오류로 중단하지 않음)
        result = case_service.get_case_detail(UID, "case-broken")
        self.assertEqual(result["case_id"], "case-broken")
        self.assertIsNone(result["patient"])
        self.assertIsNone(result["department"])

    def test_no_reference_id_skips_lookup(self):
        result = case_service.get_case_detail(UID, "case-no-ref")
        self.assertIsNone(result["patient"])
        self.assertIsNone(result["department"])
        self.get_patient.assert_not_called()
        self.get_department.assert_not_called()


if __name__ == "__main__":
    unittest.main()
