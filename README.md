# SAR Live · 3 video phát lặp trên Windows

Máy Windows chạy Linux container qua Docker Desktop. Ba tệp MP4 đóng vai trò nguồn phát. Mỗi video chạy theo thời gian riêng và tự lặp dù chưa có người xem. Người đến sau xem tại thời điểm hiện tại. Máy chủ dùng YOLO26n để nhận diện người và vẽ khung trước khi phát. Người xem không tải tệp MP4 gốc. Họ vẫn có thể ghi màn hình.

## Chạy thử trên máy Windows có RTX 5060 Ti

1. Cập nhật driver NVIDIA trên Windows. Chạy `wsl --update`, cài [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/), chọn **WSL 2** và **Linux containers**. Mở Docker Desktop. Cần Compose 2.30 trở lên. [Kiểm tra GPU](https://docs.docker.com/desktop/features/gpu/).
2. [Tải ZIP](https://github.com/duy12i1i7/sar-live/archive/refs/heads/main.zip) và giải nén. Đặt **1.mp4**, **2.mp4**, **3.mp4** vào **videos** bên cạnh Start.cmd. Dùng H.264 hoặc HEVC. Video chỉ được gắn vào container ở chế độ đọc.
3. Nhấp đúp **Start.cmd**. Lần đầu tải image CUDA và model, cần vài GB ổ trống và Internet. Trình duyệt mở http://127.0.0.1:8080/ khi dịch vụ trả lời. Kiểm tra 3/3 và CUDA. Nếu cần chạy bằng PowerShell, dùng `docker compose up -d --build sar`.
4. Nhấn Space để tạm dừng riêng trên trình duyệt, nhấn lại để theo kịp buổi phát. **Stop.cmd** dừng cả dịch vụ và Tunnel. Dừng trước khi đổi video. Máy Windows phải thức và Docker Desktop phải chạy suốt buổi.

## Chia sẻ qua Cloudflare

Chỉ làm phần này khi muốn chia sẻ ra Internet. Cần tài khoản Cloudflare, tên miền đã đưa vào Cloudflare để dùng URL cố định và kết nối WebRTC đi ra được. Không cần IP public hay mở port inbound.

1. Tạo ứng dụng [Realtime SFU](https://developers.cloudflare.com/realtime/sfu/get-started/) riêng cho SAR. Sao chép App ID và App Secret.
2. Tạo [Cloudflare Tunnel](https://developers.cloudflare.com/tunnel/get-started/) loại cloudflared trên dashboard. Sao chép riêng chuỗi token của connector. Không chạy thêm lệnh cài dịch vụ Windows. Thêm Published application route với hostname ví dụ **sar.example.com**, loại HTTP, đích **http://sar:8080**. Tên sar là tên service trong mạng Docker. Không dùng localhost ở đây.
3. Mở file **.env** do Start.cmd tạo bằng Notepad. Có thể tự sao chép .env.example thành .env. Điền bốn giá trị riêng trên máy chủ, dùng mật khẩu ngẫu nhiên tối thiểu 16 ký tự chữ và số. Không chia sẻ file này, không đưa vào Git hoặc ảnh chụp màn hình.

```dotenv
PUBLIC=1
SFU_APP_ID=
SFU_SECRET=
TUNNEL_TOKEN=
VIEW_PASSWORD=
FPS=20
ENCODER=auto
```

4. Chạy lại **Start.cmd** hoặc `docker compose --profile online up -d --build`. Mở URL HTTPS của bạn từ mạng khác. Tên đăng nhập **sar**, mật khẩu là VIEW_PASSWORD. Chỉ chia sẻ URL và mật khẩu xem với người được phép. Đổi mật khẩu và khởi động lại sau khi chia sẻ. Với nội dung nhạy cảm nên bật thêm Cloudflare Access.
5. Kiểm tra đủ ba ô và radar. Tunnel chuyển trang web, tín hiệu WebRTC và dữ liệu radar. Ba luồng H.264 đi qua Realtime SFU, không gửi video qua Tunnel công khai. Khi mở trực tiếp tại 127.0.0.1:8080, giao diện dùng ảnh JPEG từ máy chủ, độc lập với SFU kể cả khi PUBLIC=1. Mỗi camera có phiên phát riêng. Nếu SFU liên tục báo thiếu một nguồn, máy chủ tạo lại phiên của nguồn đó và trình duyệt từ xa tự kết nối lại. Đặt lại PUBLIC=0 và chạy Start.cmd để ngừng chia sẻ.

## Vận hành

- `docker compose --profile online logs -f --tail 50` để xem lỗi. Không gửi log chứa thông tin bí mật. Nếu CUDA lỗi, kiểm tra `docker compose run --rm sar nvidia-smi`. Không âm thầm chuyển YOLO sang CPU. CI đặt DEVICE=cpu riêng để thử.
- PyAV ưu tiên NVDEC và tự thử lại trên CPU nếu giải mã GPU báo lỗi. Đặt DECODER=cpu trong .env để ép giải mã bằng CPU. Mỗi nguồn ghi codec, độ phân giải và bộ giải mã khi mở, sau đó ghi FPS xử lý mỗi 15 giây. Nếu máy quá tải, video có thể chạy chậm. CUDA chạy YOLO26n ONNX 512, ngưỡng 35%. SFU dùng 720p, mục tiêu 20 fps mỗi nguồn, 2 Mbps mỗi luồng, không âm thanh. ENCODER=auto ưu tiên NVENC và chuyển sang libx264 khi không mở được encoder. Nếu GPU encode lỗi, đặt ENCODER=cpu và khởi động lại. Thử giảm FPS khi CPU bận do ba video 4K. Đây là cấu hình mục tiêu, cần đo trên máy thật.
- Nếu có web nhưng không có hình, kiểm tra thông báo SFU connected, khóa SFU và UDP đi ra cho WebRTC ở cả hai đầu. Nếu log báo ICE=checking hoặc ICE=failed, tạo [Cloudflare TURN key](https://developers.cloudflare.com/realtime/turn/generate-credentials/) và thêm TURN_KEY_ID cùng TURN_KEY_API_TOKEN (secret của TURN key) vào .env rồi chạy lại Start.cmd. Máy phát sẽ thử thêm TURN qua TLS/TCP 443. Kiểm tra local có relay trong log SFU. Trình duyệt người xem vẫn dùng kết nối trực tiếp tới SFU. HTTPS hoạt động chưa đủ để xác nhận WebRTC. Không mở port inbound. Nếu mất kết nối, ứng dụng tự thử lại.
- Dữ liệu radar và số người cập nhật riêng nên có thể lệch nhẹ so với hình. Khung được vẽ đúng trên frame đã nhận diện. Radar ước lượng theo ảnh, không phải GPS. Video phát lại có nhãn trên giao diện. AI có thể bỏ sót hoặc nhận sai.
- [Chi phí SFU](https://developers.cloudflare.com/realtime/sfu/platform/pricing/) theo lưu lượng. Với 10 người xem đủ ba luồng 2 Mbps trong một giờ, khoảng 27 GB trước overhead. Theo dõi trên dashboard Cloudflare.
- `docker compose --profile online down` dừng toàn bộ. Đừng dùng lệnh docker compose config không có -q để chia sẻ cấu hình vì nó có thể in bí mật.

## Nguồn và kiểm thử

Giao diện 3 cam từ [sar-system](https://github.com/duy12i1i7/sar-system) qua [sar-windows](https://github.com/duy12i1i7/sar-windows/tree/8f86e7e338d5962cb6b5276c2854d2fc6971d521). Dockerfile tải YOLO26n ONNX từ cùng commit và kiểm SHA-256. Mã ứng dụng và mô hình theo AGPL-3.0. Các thư viện giữ giấy phép riêng. Xem /NOTICE.txt cho giao diện.

GitHub Actions build container, tạo video thử H.264 và H.265 từ bus.jpg của Ultralytics, mở giao diện bằng Chrome, kiểm tra radar, nhận diện và phát qua vòng lặp. test_rtc.py kiểm tra bộ phát H.264 bằng hai đầu WebRTC nội bộ. CI không có GPU hay thông tin tài khoản Cloudflare.
