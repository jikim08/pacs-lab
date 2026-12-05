'''services/access_policy.py 권한 검사 테스트 (Firestore 없이 실행)'''
import unittest
from unittest.mock import patch

from src.exception import AppError, PermissionDeniedError
from src.services import access_policy


USERS = {
    "uid-registrar": {"role": "registrar", "department_id": "dept001"},
    "uid-reviewer": {"role": "reviewer", "department_id": "dept002"},
}


@patch.object(access_policy, "get_user", side_effect=USERS.get)
class RequireCaseReadTest(unittest.TestCase):
    '''케이스 조회 권한 (접근 범위: 전체)'''

    def test_registered_user_is_allowed(self, _):
        user = access_policy.require_case_read("uid-registrar")
        self.assertEqual(user["role"], "registrar")

    def test_any_role_is_allowed(self, _):
        # 접근 범위 전체: 등록 권한이 없는 역할도 조회 가능
        user = access_policy.require_case_read("uid-reviewer")
        self.assertEqual(user["role"], "reviewer")

    def test_uid_whitespace_is_stripped(self, get_user):
        access_policy.require_case_read("  uid-reviewer  ")
        get_user.assert_called_with("uid-reviewer")

    def test_unregistered_uid_is_rejected(self, _):
        with self.assertRaises(PermissionDeniedError):
            access_policy.require_case_read("uid-unknown")

    def test_empty_uid_is_rejected(self, get_user):
        for uid in ["", "   ", None]:
            with self.subTest(uid=uid):
                with self.assertRaises(PermissionDeniedError):
                    access_policy.require_case_read(uid)
        get_user.assert_not_called()

@patch.object(access_policy, "get_user", side_effect={
    "uid-registrar": {"role": "REGISTRAR"},
    "uid-reviewer": {"role": "REVIEWER"},
}.get)
class RequireCaseRegistrationTest(unittest.TestCase):
    '''케이스 등록·원본 업로드 권한 (REGISTRAR만)'''

    def test_registrar_is_allowed(self, _):
        access_policy.require_case_registration("uid-registrar")

    def test_other_role_and_unknown_user_are_rejected_as_app_error(self, _):
        for uid in ["uid-reviewer", "uid-unknown"]:
            with self.subTest(uid=uid):
                with self.assertRaises(PermissionDeniedError) as caught:
                    access_policy.require_case_registration(uid)
                self.assertIsInstance(caught.exception, AppError)


if __name__ == "__main__":
    unittest.main()
