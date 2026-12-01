'''검토 담당자 목록: repositories/user.list_reviewers → services/review.list_assignable_reviewers → ui/review_assign.load_reviewers
(Firestore 없이 실행)'''
import unittest
from unittest.mock import Mock, patch

from google.api_core.exceptions import ServiceUnavailable

from src.exception import PermissionDeniedError, StorageError
from src.repositories import user as user_repository
from src.services import review as review_service


def _document(uid: str, data: dict) -> Mock:
    document = Mock()
    document.id = uid
    document.to_dict.return_value = dict(data)
    return document


class ListReviewersRepositoryTest(unittest.TestCase):
    '''repositories/user.list_reviewers: users 컬렉션에서 REVIEWER만, 문서 ID를 uid로'''

    def setUp(self):
        # where()를 몇 번 이어 붙여도 같은 query를 돌려주게 해서 조건을 모두 기록한다
        self.query = Mock()
        self.query.where.return_value = self.query
        self.query.stream.return_value = [
            _document("u1", {"name": "검토1", "role": "REVIEWER", "department_id": "dept001"}),
            _document("u2", {"name": "검토2", "role": "REVIEWER", "department_id": "dept002"}),
        ]
        self.db = Mock()
        self.db.collection.return_value = self.query
        self.enterContext(patch.object(user_repository, "get_db", return_value=self.db))

    def filters(self) -> list[tuple]:
        return [
            (call.kwargs["filter"].field_path, call.kwargs["filter"].op_string, call.kwargs["filter"].value)
            for call in self.query.where.call_args_list
        ]

    def test_returns_reviewers_with_uid_from_document_id(self):
        reviewers = user_repository.list_reviewers()

        self.db.collection.assert_called_once_with("users")
        self.assertEqual(self.filters(), [("role", "==", "REVIEWER")])
        self.assertEqual([r["uid"] for r in reviewers], ["u1", "u2"])
        self.assertEqual(reviewers[0]["name"], "검토1")

    def test_department_filter_is_added_and_trimmed(self):
        user_repository.list_reviewers(" dept001 ")

        self.assertEqual(self.filters(), [("role", "==", "REVIEWER"), ("department_id", "==", "dept001")])

    def test_no_reviewers_is_empty_list(self):
        self.query.stream.return_value = []

        self.assertEqual(user_repository.list_reviewers(), [])

    def test_blank_department_id_means_no_department_filter(self):
        # PR #38 규칙: 빈 문자열·공백은 None과 같이 '진료과 조건 없음'
        for department_id in [None, "", "   "]:
            with self.subTest(department_id=department_id):
                self.query.where.reset_mock()
                user_repository.list_reviewers(department_id)
                self.assertEqual(self.filters(), [("role", "==", "REVIEWER")])

    def test_firestore_failure_raises_storage_error(self):
        self.query.stream.side_effect = ServiceUnavailable("down")

        with self.assertRaises(StorageError):
            user_repository.list_reviewers()


class ListAssignableReviewersServiceTest(unittest.TestCase):
    '''services/review.list_assignable_reviewers: 배정 권한(관리자)이 있어야 목록 제공'''

    def setUp(self):
        self.policy = self.enterContext(patch.object(review_service, "access_policy"))
        self.list_reviewers = self.enterContext(patch.object(review_service, "list_reviewers"))
        self.list_reviewers.return_value = [{"uid": "u1", "name": "검토1"}]

    def test_admin_gets_reviewers(self):
        result = review_service.list_assignable_reviewers("admin")

        self.assertEqual(result, [{"uid": "u1", "name": "검토1"}])
        self.policy.require_case_assignment.assert_called_once_with("admin")
        self.list_reviewers.assert_called_once_with()

    def test_non_admin_is_rejected_without_query(self):
        self.policy.require_case_assignment.side_effect = PermissionDeniedError("관리자만 검토 담당자를 배정할 수 있습니다.")

        with self.assertRaises(PermissionDeniedError):
            review_service.list_assignable_reviewers("reviewer")
        self.list_reviewers.assert_not_called()


class LoadReviewersUiTest(unittest.TestCase):
    '''ui/review_assign.load_reviewers: 서비스 결과의 uid·name으로 Reviewer 목록(이름순)을 만든다'''

    def test_builds_sorted_reviewers_from_service(self):
        from src.ui import review_assign

        rows = [{"uid": "u2", "name": "나검토"}, {"uid": "u1", "name": "가검토"}, {"name": "uid 없음"}]
        with patch.object(review_service, "list_assignable_reviewers", return_value=rows) as service:
            reviewers = review_assign.load_reviewers(Mock(uid="admin"))

        service.assert_called_once_with("admin")
        self.assertEqual([(r.uid, r.name) for r in reviewers], [("u1", "가검토"), ("u2", "나검토")])


if __name__ == "__main__":
    unittest.main()
