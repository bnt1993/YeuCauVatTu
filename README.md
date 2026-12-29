# YeuCauVatTu

Phần mềm web nội bộ để đặt vật tư theo mã SAP, duyệt nhiều cấp và gửi mail cho cấp tiếp theo.

Nhân viên yêu cầu → Nhân viên kho → Sup → Head of Hall → Head of Maintenance

- Mỗi lần duyệt, cấp tiếp theo nhận mail có đường dẫn mở thẳng phiếu. Trả về thì phiếu quay lại cấp ngay trước.
- Phiếu 12 cột: Date, Area, SAP, Description, Part No, Supplier, Qty need to order, Order type, Reorder point, Min lot size, Unit, Note. Gõ tay, dán từ Excel hoặc nhập file mẫu, kèm ảnh.
- Tạo tài khoản hàng loạt từ file Excel: ID, Họ và tên, Chức vụ, Level, Vai trò, Email.
- Người duyệt thay khi vắng mặt, nhắc duyệt tự động.
- Theo dõi sau khi duyệt: đã đặt hàng (PR/PO), hàng về, đã giao.
- Danh mục mã SAP, tồn kho từ file LX02 hoặc nối app Trung tâm Vật tư, cảnh báo đặt trùng.
- Báo cáo theo vật tư, máy, khu vực và thời gian chờ ở từng cấp.
- Phân quyền theo hall. Bắt đầu với Hall 1, gồm các khu vực KS, VK, TOOLROOM.

## Cài trên Windows, không cần Python

1. Mở mục [Actions](../../actions), chọn lần chạy mới nhất có dấu xanh, tải **DatVatTu-exe** ở phần Artifacts.
2. Giải nén vào `C:\DatVatTu`, mở `DatVatTu.exe`. Máy chủ chạy và cửa sổ phần mềm tự hiện.

## Cài từ mã nguồn

1. Tải mã nguồn (Code → Download ZIP), giải nén vào ổ đĩa, ví dụ `C:\DatVatTu`.
2. Cài Python từ [python.org](https://www.python.org/downloads/), tick “Add python.exe to PATH”.
3. Mở `CHAY-THU.bat` để thử với tài khoản mẫu, hoặc `CHAY-PHAN-MEM.bat` để chạy thật và tạo tài khoản quản trị.
4. Chạy `TU-CHAY-CUNG-MAY-CHU.bat` và chọn Yes để phần mềm tự bật cùng máy chủ.

Hướng dẫn đầy đủ, gồm cả phần IT cấu hình mail Microsoft 365, nằm trong `HUONG-DAN.html`.

## Không đưa lên GitHub

Thư mục `data` chứa phiếu, ảnh, tài khoản và mật khẩu gửi mail. Thư mục này đã được loại trừ trong `.gitignore`.

## Các file chính

| File | Nội dung |
| --- | --- |
| `app.py` | Các trang web và phân quyền |
| `flow.py` | Quy trình duyệt và nội dung mail |
| `jobs.py` | Việc chạy nền: nhắc duyệt, duyệt thay, đồng bộ tồn kho |
| `stock.py` | Danh mục mã SAP, tồn kho, nối app Trung tâm Vật tư |
| `report.py` | Số liệu báo cáo |
| `mailer.py` | Gửi mail qua Microsoft Graph hoặc SMTP |
| `excel.py` | File mẫu và đọc file Excel |
| `db.py` | Cơ sở dữ liệu SQLite và sao lưu |
| `may-chu.ps1` | Đăng ký chạy nền cùng Windows |

Đóng gói `.exe` trên Windows: `pip install -r requirements.txt pyinstaller pystray`, rồi `python dong_goi.py`. Kết quả nằm trong `dist/DatVatTu`. GitHub Actions cũng tạo sẵn bản này sau mỗi lần cập nhật, trong mục Artifacts của lần chạy.

Cảnh 3D ở trang đăng nhập nằm trong `login-scene/`. Sửa xong chạy `npm install && npm run build` trong thư mục đó.

Chạy kiểm tra: `pip install -r requirements.txt requests`, rồi `python tests/kiem_tra.py`.
