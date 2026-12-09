# takeScreen

GNOME(Wayland·X11)용 스크린샷 · 화면 녹화 도구입니다.
화면 공유 포털(xdg-desktop-portal)과 PipeWire, GStreamer로 동작하고, 찍은 결과는 미리보기에서 확인한 뒤 저장합니다.

## 기능

- **스크린샷 / 녹화**: 전체 화면, 창, 영역 중에서 고릅니다.
  - 창 모드는 그림자와 투명 여백 없이 창만 찍습니다.
  - 마우스 커서는 찍히지 않습니다.
- **미리보기**: 찍은 결과는 바로 저장되지 않고 미리보기 창에 먼저 뜹니다.
  - [저장]을 눌러야 저장되고, [버리기]나 창 닫기는 버립니다.
  - 스크린샷은 [복사]로 클립보드에 넣을 수 있습니다.
- **모자이크**: 스크린샷 미리보기에서 드래그한 부분을 모자이크합니다. [되돌리기]로 하나씩 취소할 수 있고, 저장·복사·AI 질문에는 모자이크된 이미지가 쓰입니다.
- **AI에게 묻기**: 스크린샷을 로컬 [ollama](https://ollama.com) 비전 모델에 보내 질문합니다. 설명 / 번역 / 에러 원인 버튼이 있고, 화면은 내 컴퓨터 밖으로 나가지 않습니다. 앞의 질문과 답을 기억해서 이어 물을 수 있고, 답이 길면 [■ 중지]로 멈출 수 있고, 쓸 모델은 창에서 고를 수 있습니다.
- **스크롤 캡처**: 영역을 고른 뒤 그 안의 내용을 스크롤하면, 프레임을 이어 붙여 긴 PNG 한 장을 만듭니다.
- **GIF로 저장**: 녹화를 GIF로 내보냅니다(10fps, 가로 최대 800px, 앞 30초까지).
- **리플레이**: 켜 두면 화면을 계속 녹화하면서 최근 30~35초만 남깁니다. 방금 지나간 장면을 저장할 때 씁니다.
- **상단바 메뉴와 단축키**: 창을 열지 않고 바로 찍을 수 있습니다.
- **화면 선택 기억**: 전체 화면 모드에서는 처음 한 번 고른 화면을 기억해서, 다음부터는 화면 공유 창 없이 바로 찍습니다. 창 모드는 매번 고릅니다.

## 요구 사항

- Linux, GNOME Wayland 또는 X11 (Ubuntu 24.04에서 확인). X11에서 한글을 입력하려면 아래 `ibus-gtk4`가 필요합니다.
- Python 3, `python3-gi`, GTK 4, GStreamer와 PipeWire: Ubuntu에 기본으로 들어 있습니다.

추가로 설치할 것:

```sh
sudo apt install gstreamer1.0-plugins-ugly   # 녹화(MP4, x264 인코더)
sudo apt install gstreamer1.0-libav          # 녹화 미리보기·GIF 변환(H.264 디코더)
sudo apt install python3-pil                 # GIF로 저장
sudo apt install gir1.2-ayatanaappindicator3-0.1   # 상단바 아이콘
sudo apt install ibus-gtk4                   # X11 세션에서 한글 입력(GTK 4는 XIM을 지원하지 않음)
```

AI에게 묻기를 쓰려면 ollama가 실행 중이고 비전 모델이 받아져 있어야 합니다.

```sh
ollama pull gemma4:12b
```

AI 창 오른쪽 위의 모델 목록에서 비전 모델을 바꿀 수 있습니다. 설치된 ollama 모델 중 이미지를 이해하는 대화 모델만 보이고, 고른 모델은 기억합니다. 기본값과 서버 주소는 `ai.py` 맨 위의 `DEFAULT_MODEL`, `BASE`에 있습니다.
빠른 답을 위해 모델의 생각(thinking) 단계는 꺼 두고(따져 볼 질문은 [깊게 생각]을 켜세요), AI 창을 열 때 모델을 미리 메모리에 올립니다.

## 실행

```sh
python3 takescreen.py
```

1. 모드(전체 화면 / 창 / 영역)를 고르고 [스크린샷], [녹화], [스크롤 캡처] 중 하나를 누릅니다.
2. 처음에는 시스템 화면 공유 창이 뜹니다. 화면이나 창을 고르세요.
3. 영역 모드에서는 멈춘 화면 위에 드래그해서 영역을 고릅니다. Esc를 누르면 취소됩니다.
4. 찍거나 녹화를 [■ 정지]하면 미리보기가 뜹니다.

저장 위치는 [저장 위치…]로 고르면 기억합니다. 고르지 않으면 스크린샷은 `~/사진`(Pictures), 녹화와 GIF는 `~/비디오`(Videos)에 저장됩니다.
파일 이름은 `takeScreen_날짜_시간.png|mp4|gif`이고, 같은 초에 여러 번 찍으면 `_2`, `_3`이 붙습니다.

### 스크롤 캡처 요령

- 영역은 스크롤되는 내용 안쪽만 잡습니다. 위아래의 고정 메뉴나 툴바는 빼세요.
- 고른 영역 위에서 마우스 휠을 한 칸씩 일정하게 내립니다. 한 번에 영역 높이의 절반 이상 내려가면 앞 장면과 겹치는 부분이 없어서 그 장면을 놓칩니다.
- 끝까지 내렸으면 [■ 정지]를 누릅니다. 놓친 장면이 있으면 상태줄에 몇 개를 건너뛰었는지 나옵니다.
- 아래로 스크롤하는 것만 지원합니다. 넓은 단색 배경, 애니메이션, 하단 고정 바가 있는 화면은 잘 안 붙을 수 있습니다.

## 상단바와 단축키

```sh
python3 tray.py
```

상단바에 아이콘이 생기고, 메뉴에서 바로 쓸 수 있는 항목은 다음과 같습니다. takeScreen이 꺼져 있으면 먼저 켭니다.
- 모드별 스크린샷 / 녹화
- 녹화 정지
- 스크롤 캡처
- 리플레이 켜기/끄기, 리플레이 저장

같은 동작을 명령으로도 부를 수 있어서, GNOME 설정 → 키보드 → 사용자 지정 단축키에 걸어 두면 편합니다.

| 명령 | 동작 |
|---|---|
| `python3 tray.py shot 0` / `1` / `2` | 전체 화면 / 창 / 영역 스크린샷 (번호를 빼면 전체 화면) |
| `python3 tray.py record 0` / `1` / `2` | 녹화 시작, 녹화 중이면 정지 |
| `python3 tray.py stop` | 녹화 정지 |
| `python3 tray.py scroll` | 스크롤 캡처 시작 / 정지 |
| `python3 tray.py replay` | 리플레이 켜기 / 끄기 |
| `python3 tray.py replay_save` | 리플레이 저장 (최근 30~35초) |

예: Ctrl+Alt+1~3은 `shot 0`~`2`에, Ctrl+Alt+R은 `record 0`에 걸 수 있습니다.

로그인할 때 상단바 아이콘을 자동으로 띄우려면, `takescreen-tray.desktop`의 `Exec=` 경로를 이 폴더로 고친 뒤 복사하세요.

```sh
cp takescreen-tray.desktop ~/.config/autostart/
```

## 실행파일 빌드 (선택)

```sh
./build.sh   # → dist/takescreen
```

PyInstaller로 GStreamer 플러그인까지 묶은 실행파일 하나(약 190MB)를 만듭니다.
시스템의 PyGObject, GTK 4, GStreamer를 사용하므로 빌드한 것과 같은 배포판에서만 동작합니다.
`tray.py`는 `dist/takescreen`이 있으면 그것을 실행하고, 없으면 `takescreen.py`를 실행합니다.

앱 메뉴에 등록하려면 `dev.any.takeScreen.desktop`의 `Exec=` 경로를 고친 뒤 아이콘과 함께 복사합니다.

```sh
cp dev.any.takeScreen.desktop ~/.local/share/applications/
cp icon.svg ~/.local/share/icons/hicolor/scalable/apps/dev.any.takeScreen.svg
```

## 테스트

```sh
python3 test_takescreen.py && python3 test_ai.py && python3 test_scrollshot.py
```

## 파일 구성

| 파일 | 내용 |
|---|---|
| `takescreen.py` | 메인 앱: 포털 세션, 캡처, 녹화, 영역 선택, 미리보기 |
| `tray.py` | 상단바 아이콘과 명령줄 (GTK 3, 별도 프로세스) |
| `mosaic.py` | 미리보기의 모자이크 편집 |
| `ai.py` | ollama에 묻기 |
| `config.py` | 설정 파일 읽기/쓰기 |
| `scrollshot.py` | 스크롤 캡처: 프레임 수집과 이어 붙이기 |
| `gifsave.py` | MP4를 GIF로 변환 |
| `replay.py` | 리플레이 버퍼 |

## 알아둘 점

- 설정은 `~/.config/takeScreen/`에 저장됩니다. `folder`는 저장 위치, `token`은 기억한 화면, `model`은 고른 AI 모델입니다. 화면 공유 창을 다시 띄우려면 `token`을 지우세요.
- GTK 렌더러는 기본으로 `gl`을 씁니다. 일부 NVIDIA 환경에서 기본 렌더러(ngl)가 큰 이미지를 검게 그리기 때문입니다. 바꾸려면 `GSK_RENDERER=ngl python3 takescreen.py`처럼 실행하세요.
- 녹화 중에 창 크기가 바뀌면 녹화가 멈춥니다. 그때까지 녹화된 부분은 미리보기로 뜹니다.
- 스크린샷을 [복사]한 경우, 붙여넣기는 takeScreen이 켜져 있는 동안만 됩니다(Wayland 클립보드 동작 방식).

## 라이선스

[MIT](LICENSE)
