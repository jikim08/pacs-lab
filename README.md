# PACS Lab

**의료영상의 등록·조회·처리·검토를 위한 교육용 웹 PACS**

PACS Lab은 공개 의료영상과 모의 환자 데이터를 활용해 검사 등록부터 검토 완료까지의 업무를 경험할 수 있는 웹 애플리케이션입니다.
등록 담당자, 검토 담당자, 업무 담당자가 역할에 따라 검사를 관리하고, 영상 처리 결과와 검토 기록을 함께 확인할 수 있습니다.

기본 영상 처리 알고리즘과 AI 폐 분할 기능을 제공하여 원본 영상과 처리 결과를 비교하고 관심 영역을 분석할 수 있습니다.

## 서비스 접속 및 시연 계정

배포 주소: [http://s.jedutools.io:20184](http://s.jedutools.io:20184)

아래 계정으로 로그인해 역할별 기능을 확인할 수 있습니다.

| 역할 | 아이디 | 비밀번호 |
|---|---|---|
| 등록 담당자 | `registration@pacs.lab` | `qwer1234` |
| 운영 담당자 | `taskmanager@pacs.lab` | `qwer1234` |
| 검토 담당자 | `reviewer@pacs.lab` | `qwer1234` |

## 주요 기능

| 기능 | 설명 |
|---|---|
| 검사 등록·수정 | 환자 정보를 조회하고 검사명·장비·DICOM 영상을 등록합니다. 본인이 등록한 미배정 검사는 검사명과 원본 영상을 수정할 수 있습니다. |
| 검사 검색·현황 | 환자명·환자 ID·검사 ID로 검색하고 등록일·검사 장비·검토 상태로 필터링합니다. 상태별 검사 수와 내 담당 검사를 확인할 수 있습니다. |
| 담당자 배정 | 검사별 검토 담당자를 배정·변경하고 배정 이력을 확인합니다. |
| 의료영상 뷰어 | 검사에 포함된 원본 영상을 선택하고 확대·축소·이동·밝기·대비 조정과 원본·처리 결과 비교를 수행합니다. |
| 관심 영역 분석 | ROI를 선택해 평균·분산·히스토그램을 확인하고, DICOM 픽셀 간격을 이용해 거리를 측정합니다. |
| 영상 처리 | 명암 개선, 노이즈 제거, 경계 검출, AI 폐 분할을 적용하고 처리 결과를 저장합니다. |
| 검토 기록 | 영상 메모와 요약 리포트를 작성하고 검토 상태 및 변경 이력을 관리합니다. |
| 사용자 인증 | 계정으로 로그인하고 역할과 검사 배정에 따라 기능을 이용합니다. |

## 사용자 역할

| 사용자 | 주요 업무 |
|---|---|
| 등록 담당자 | 환자 조회, 검사·원본 영상 등록, 본인이 등록한 미배정 검사 수정 |
| 검토 담당자 | 배정된 검사 열람, 영상 처리·분석, 메모·리포트 작성, 검토 완료 |
| 업무 담당자 | 검사 현황 확인, 검토 담당자 배정·변경 |

## 사용 흐름

1. **검사 등록** — 등록 담당자가 환자를 조회하고 검사 정보와 DICOM 영상을 등록합니다.
2. **검토 배정** — 업무 담당자가 검사를 확인하고 검토 담당자를 배정합니다.
3. **영상 확인** — 검토 담당자가 내 담당 검사에서 영상을 열고 검토를 시작합니다.
4. **처리·기록** — 영상을 조정·분석하고 처리 결과, 메모, 요약 리포트를 저장합니다.
5. **검토 완료** — 요약 리포트 작성 후 검토를 완료합니다.

검사는 다음 상태로 관리합니다.

```text
미배정 → 배정 완료 → 검토 중 → 검토 완료
```

## 영상 처리와 분석

| 알고리즘 | 용도 |
|---|---|
| CLAHE | 국소 대비를 개선해 영상의 명암 차이를 강조 |
| Median Filter | 주변 픽셀의 중앙값을 이용해 노이즈 완화 |
| Canny | 영상의 경계 검출 |
| AI Segmentation | 흉부 X선 영상에서 폐 영역 분할 |

알고리즘별 설정을 조절하고 원본과 결과를 나란히 비교할 수 있습니다.
처리 결과는 원본을 유지한 채 별도 이미지로 저장하며, 적용한 알고리즘과 설정도 함께 기록합니다.
관심 영역(ROI)의 평균·분산·히스토그램으로 선택한 영역의 픽셀 분포를 살펴볼 수 있습니다.

### AI 폐 분할

**CXAS U-Net / ResNet-50** 사전학습 모델을 사용해 흉부 정면 X선 영상의 폐 영역을 분할합니다.

- **폐 영역 영상:** 폐 내부의 원본 픽셀을 유지하고 나머지를 검게 표시합니다.
- **이진 마스크:** 폐 영역을 흰색, 나머지를 검은색으로 표시합니다.
- **임계값 조절:** 분할에 포함할 영역의 기준을 조절합니다.
- **결과 비교·저장:** 원본과 분할 결과를 비교하고 결과 이미지와 처리 설정을 저장합니다.

TorchXRayVision의 모델을 사용하며, 결과는 원본 영상 크기에 맞춰 표시합니다.

## 지원 영상

- **검사 등록:** DICOM(`.dcm`), 파일당 최대 20 MiB
- **DICOM 대상:** 단일 프레임 회색조 영상(`MONOCHROME1`, `MONOCHROME2`)
- **영상 디코딩:** DICOM, PNG, JPEG
- **처리 결과:** PNG 이미지

거리 측정에는 DICOM에 기록된 픽셀 간격 정보를 사용합니다.
압축된 DICOM은 압축 방식에 따라 추가 디코더가 필요할 수 있습니다.

## 사용 기술

| 영역 | 기술 |
|---|---|
| 웹 애플리케이션 | Python, Streamlit |
| 사용자 인증 | Firebase Authentication |
| 데이터 관리 | Cloud Firestore |
| 영상 처리 | NumPy, OpenCV, Pillow, pydicom |
| AI 모델 | PyTorch, torchvision, TorchXRayVision, CXAS U-Net / ResNet-50 |
| 서버 환경 | 전북대학교 JCloud, Ubuntu |

검사 정보·담당자·검토 기록과 파일 메타데이터는 Firestore에서 관리하고,
원본 영상과 처리 결과 파일은 서버 파일시스템에 저장합니다.

## 실행 방법

Python 3.11 이상과 Firebase 프로젝트가 필요합니다.
Firebase Authentication 계정과 Firestore의 사용자·환자·진료과 데이터를 준비한 뒤 실행합니다.

```bash
git clone https://github.com/jikim08/pacs-lab.git
cd pacs-lab

python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt "streamlit==1.67.0"

cp .env.example .env
```

[환경변수 예시](.env.example)를 참고해 `.env`에 Firebase 설정과 서비스 계정 JSON 경로를 입력합니다.
이미 `.env`가 있다면 기존 설정을 사용합니다.

```bash
python -m streamlit run app.py
```

브라우저에서 `http://localhost:8501`로 접속합니다.
AI 폐 분할 모델 가중치는 최초 사용 시 다운로드됩니다.

## 관련 문서

프로젝트의 세부 요구사항, 업무 흐름, 아키텍처와 데이터 설계는 [docs/](docs/)의 문서를 참고하세요.

- [프로젝트 계획](docs/01_Project_Plan.md)
- [요구사항 정의](docs/02_Requirements_SRS.md)
- [업무 흐름과 권한](docs/03_Workflow_RBAC.md)
- [아키텍처와 데이터](docs/04_Architecture_Data.md)
- [파일 구성](docs/05_File_Architecture.md)

## AI 모델 출처

- [CXAS — Chest X-Ray Anatomy Segmentation](https://github.com/ConstantinSeibold/ChestXRayAnatomySegmentation)
- [TorchXRayVision](https://github.com/mlmed/torchxrayvision)
- [사용한 모델 래퍼](https://github.com/mlmed/torchxrayvision/blob/main/torchxrayvision/baseline_models/chestx_anatomy/__init__.py)

사용한 래퍼는 CXAS 모델과 가중치의 라이선스를 Creative Commons Attribution-NonCommercial-ShareAlike로 표기합니다.
