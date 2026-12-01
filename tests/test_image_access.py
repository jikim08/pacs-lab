'''services/image.py 영상 조회·다운로드의 케이스별 권한 (Firestore 없이 실행)'''
import unittest
from unittest.mock import patch

from src.exception import NotFoundError, PermissionDeniedError
from src.services import image as image_service


CASE = {"case_id": "C1", "status": "검토 중"}
FILE = {"file_id": "F1", "case_id": "C1", "kind": "ORIGINAL", "storage_path": "cases/C1/files/F1.png"}
ASSIGNMENT = {"case_id": "C1", "user_id": "reviewer"}
DENIED = PermissionDeniedError("본인에게 배정된 케이스만 작업할 수 있습니다.")


class ImageAccessTest(unittest.TestCase):
    def setUp(self):
        def start(name):
            return self.enterContext(patch.object(image_service, name))

        self.policy = start("access_policy")
        self.cases = start("cases")
        self.images = start("images")
        self.reviews = start("reviews")
        self.storage = start("file_storage")

        self.cases.get_case.return_value = CASE
        self.images.get_file_info.return_value = FILE
        self.reviews.get_case_assignment.return_value = ASSIGNMENT
        self.storage.read_file.return_value = b"png"

    def test_download_checks_case_access_with_assignment(self):
        info, data = image_service.download_image("reviewer", "F1")

        self.assertEqual((info, data), (FILE, b"png"))
        self.reviews.get_case_assignment.assert_called_once_with("C1")
        self.policy.require_case_access.assert_called_once_with("reviewer", CASE, ASSIGNMENT)

    def test_unassigned_reviewer_cannot_download(self):
        self.policy.require_case_access.side_effect = DENIED

        with self.assertRaises(PermissionDeniedError):
            image_service.download_image("other", "F1")
        self.storage.read_file.assert_not_called()

    def test_unassigned_reviewer_cannot_list_images(self):
        self.policy.require_case_access.side_effect = DENIED

        with self.assertRaises(PermissionDeniedError):
            image_service.list_images("other", "C1")
        self.images.list_case_files.assert_not_called()

    def test_missing_case_is_not_found_before_access_check(self):
        self.cases.get_case.return_value = None

        with self.assertRaises(NotFoundError):
            image_service.list_images("reviewer", "C9")
        self.policy.require_case_access.assert_not_called()


if __name__ == "__main__":
    unittest.main()
