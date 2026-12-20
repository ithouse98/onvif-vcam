## English

ONVIF VCam 1.5.1 brings SIP audio to the Windows portable edition and improves ONVIF and RTSP playback stability.

- **SIP audio for Genetec Sipelia.** Register the virtual speaker and softphone as separate SIP extensions. The speaker supports auto-answer, **Paging** for Windows audio playback, and **Echo** for testing the audio path. The softphone makes and receives calls using the audio devices of the Windows PC running VCam.
- **Windows notification area.** Right-click the tray icon to start, stop, or restart the ONVIF service. Double-click to open the web panel. The tray menu lets each Windows user control whether their icon opens at sign-in.
- **ONVIF and RTSP stability.** Reapplying ONVIF profile settings keeps active streams connected when the video configuration is unchanged. The server tolerates transient UDP errors and keeps RTP timing continuous across encoder stalls and source replacement.
- **Tested.** TCP, UDP, and RTSP-over-HTTP each decoded 80 seconds while ONVIF Media and Media2 settings were reapplied. FFmpeg and GStreamer resumed playback on the same RTSP session after an encoder process was terminated. All 25 camera-panel checks and local SIP checks passed. Paging was also verified with Genetec Sipelia and Windows speaker playback.

### Downloads

- **ONVIF-VCam-1.5.1-Portable-win64.zip** contains the Windows x64 application and SIP engine. Extract it and run `START.bat`. Use `TRAY.bat` to open the tray icon by hand and `SIP-PHONE.bat` to open the SIP tab.
- **ONVIF-VCam-1.5.1-Source.zip** contains the source and build scripts. The SIP setup guide is in `docs/SIP-Sipelia.fa.md`.

## فارسی

- **اسپیکر و تلفن SIP برای Genetec Sipelia.** هرکدام با داخلی جدا رجیستر می‌شوند. اسپیکر در حالت **Paging** صدا را از خروجی ویندوز پخش می‌کند و در حالت **Echo** صدا را برمی‌گرداند. تلفن، تماس ورودی و خروجی را با میکروفون و بلندگوی کامپیوتر میزبان برقرار می‌کند.
- **آیکون کنار ساعت ویندوز.** راست‌کلیک برای شروع، توقف و راه‌اندازی مجدد سرویس است. دوبار کلیک پنل وب را باز می‌کند. اجرای خودکار آیکون هنگام ورود به ویندوز از همان منو قابل تغییر است.
- **پایداری ONVIF و RTSP.** اعمال دوبارهٔ تنظیمات یکسان ONVIF و خطاهای گذرای UDP دیگر نشست فعال را قطع نمی‌کنند. زمان‌بندی RTP پس از وقفهٔ انکودر پیوسته می‌ماند.
- **تست‌ها.** پخش روی هر سه مسیر TCP، UDP و تونل HTTP به مدت ۸۰ ثانیه تأیید شد. بازیابی پخش پس از توقف انکودر در هر دو موتور FFmpeg و GStreamer آزمایش شد. Paging در Genetec Sipelia و پخش از خروجی ویندوز هم تأیید شد.

برای اجرا، بستهٔ **Portable-win64** را استخراج کنید و `START.bat` را بزنید. راهنمای فارسی Sipelia در `docs/SIP-Sipelia.fa.md` داخل بسته است.
