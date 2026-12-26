package local.elfare.kamera;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.ImageFormat;
import android.graphics.YuvImage;
import android.media.Image;
import android.media.ImageReader;
import android.net.wifi.WifiManager;
import android.graphics.Rect;
import android.hardware.camera2.CameraCaptureSession;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraDevice;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CameraMetadata;
import android.hardware.camera2.CaptureRequest;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.hardware.display.DisplayManager;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaFormat;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import android.os.SystemClock;
import android.text.InputType;
import android.util.Range;
import android.util.Size;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.Surface;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.security.SecureRandom;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;

/**
 * ElFare Kamera: the phone camera as a low-delay camera for ElFare on the same Wi-Fi.
 *
 * Camera2 draws into the on-screen preview and an ImageReader at the same time.
 * Link sends the requested JPEG pictures to ElFare. Everything stops when the app
 * leaves the screen, as Android allows the camera only in the foreground.
 */
public class MainActivity extends Activity implements SurfaceHolder.Callback, Link.Listener {
    private static final int ASK_CAMERA = 1;
    private static final long DIM_AFTER = 15000;
    /** No encoded frame for this long while the camera runs: the encoder or camera stalled. */
    private static final long STALL_AFTER = 700;
    /** No first frame this long after the camera opened. */
    private static final long FIRST_FRAME_WITHIN = 4000;
    /** 0: low-delay encoder hints; 1: plain encoder; 2: plain encoder and no fixed frame rate. */
    private static final int SIMPLEST = 2;
    private static final int WANT_WIDTH = 640, WANT_HEIGHT = 480;
    private static final int PEDAL_WIDTH = 160; // PC preview, recognition uses 128x96

    private final Handler ui = new Handler(Looper.getMainLooper());
    private SharedPreferences prefs;
    private DisplayManager displays;
    private FrameLayout stage;
    private SurfaceView view;
    private TextView status;
    private Button light;

    private boolean resumed, surfaceReady, pendingOpen, front;
    private volatile boolean running, torch;
    private String problem = "";

    // The chosen camera.
    private String cameraId;
    private Size size;
    private Range<Integer> fpsRange;
    private volatile int sensorOrientation;
    private volatile boolean cameraFront;
    private boolean flash, continuousFocus;
    private volatile int displayDegrees;

    // The running camera.
    private HandlerThread cameraThread;
    private Handler cameraHandler;
    private volatile CameraDevice camera;
    private volatile CameraCaptureSession session;
    private volatile MediaCodec encoder;
    private Surface encoderSurface;
    private Thread drain;
    private ImageReader reader;
    /** Keeps the phone's Wi-Fi out of power saving: it lost most packets and stalled for seconds. */
    private WifiManager.WifiLock wifiLock;
    private HandlerThread jpegThread;
    /** JPEG quality: small pictures for the Wi-Fi, good enough for hands and feet. */
    private static final int QUALITY = 60;
    private volatile Link link;
    private volatile byte[] lastConfig;
    /** Encoder settings level, see SIMPLEST; kept in the "kodlayici" preference. */
    private int level;
    private volatile long openedAt, lastOutput;
    /** Pictures from the camera, the last one's time, and camera restarts: also reported to the PC. */
    private volatile int images, restarts;
    private volatile long lastImage;
    private long reportedAt;
    private final Runnable watchdog = new Runnable() {
        @Override
        public void run() {
            if (!running || camera == null && session == null && reader == null) {
                return;
            }
            long now = SystemClock.elapsedRealtime();
            long last = lastImage;
            boolean stalled = last == 0 ? now - openedAt > FIRST_FRAME_WITHIN : now - last > STALL_AFTER;
            if (stalled) {
                // The camera stopped giving pictures (seen on a Samsung A04 after a second or
                // two): open it again, the connection to the computer stays.
                restarts++;
                closeCamera();
                openCamera();
                return;
            }
            ui.postDelayed(this, 250);
        }
    };

    private final DisplayManager.DisplayListener rotationWatch = new DisplayManager.DisplayListener() {
        @Override
        public void onDisplayAdded(int id) {
        }

        @Override
        public void onDisplayRemoved(int id) {
        }

        @Override
        public void onDisplayChanged(int id) {
            readRotation();
        }
    };

    private final Runnable tick = new Runnable() {
        @Override
        public void run() {
            status.setText(describe());
            long now = SystemClock.elapsedRealtime();
            Link l = link;
            if (l != null && now - reportedAt >= 1000) {
                reportedAt = now;
                l.report("kamera_resim=" + images + " yeniden_acma=" + restarts
                        + " son_resim_ms=" + (lastImage == 0 ? -1 : now - lastImage)
                        + " sorun=" + (problem.isEmpty() ? "-" : problem.replace(' ', '_')));
            }
            ui.postDelayed(this, 500);
        }
    };

    private final Runnable dim = () -> setBrightness(0.02f);

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        prefs = getSharedPreferences("elfare", MODE_PRIVATE);
        front = prefs.getBoolean("on_kamera", false);
        level = Math.min(SIMPLEST, Math.max(0, prefs.getInt("kodlayici", 0)));
        if (!prefs.contains("kimlik")) {
            String id = String.format(Locale.ROOT, "%016x", new SecureRandom().nextLong());
            prefs.edit().putString("kimlik", id).apply();
        }
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
                | WindowManager.LayoutParams.FLAG_FULLSCREEN);
        build();
        displays = (DisplayManager) getSystemService(Context.DISPLAY_SERVICE);
        displays.registerDisplayListener(rotationWatch, ui);
        readRotation();
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.CAMERA}, ASK_CAMERA);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        resumed = true;
        hideBars();
        readRotation();
        wake();
        holdWifi(true);
        ui.post(tick);
        maybeStart();
    }

    @SuppressWarnings("deprecation")
    private void holdWifi(boolean on) {
        try {
            if (on && wifiLock == null) {
                WifiManager wifi = (WifiManager) getApplicationContext().getSystemService(Context.WIFI_SERVICE);
                int mode = Build.VERSION.SDK_INT >= 29 ? WifiManager.WIFI_MODE_FULL_LOW_LATENCY
                        : WifiManager.WIFI_MODE_FULL_HIGH_PERF;
                wifiLock = wifi.createWifiLock(mode, "elfare:kamera");
                wifiLock.setReferenceCounted(false);
                wifiLock.acquire();
            } else if (!on && wifiLock != null) {
                wifiLock.release();
                wifiLock = null;
            }
        } catch (RuntimeException ignored) {
            // Without the lock the stream still works, only with Wi-Fi power saving.
        }
    }

    @Override
    protected void onPause() {
        resumed = false;
        ui.removeCallbacks(tick);
        ui.removeCallbacks(dim);
        stopAll();
        holdWifi(false);
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        displays.unregisterDisplayListener(rotationWatch);
        super.onDestroy();
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        if (code != ASK_CAMERA) {
            return;
        }
        if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) {
            problem = "";
            maybeStart();
        } else {
            problem = "Kamera izni verilmedi. Ayarlar > Uygulamalar > ElFare Kamera > İzinler";
        }
    }

    @Override
    public boolean dispatchTouchEvent(MotionEvent event) {
        if (event.getAction() == MotionEvent.ACTION_DOWN) {
            wake();
        }
        return super.dispatchTouchEvent(event);
    }

    // ---- Screen ----

    private void build() {
        stage = new FrameLayout(this) {
            @Override
            protected void onLayout(boolean changed, int l, int t, int r, int b) {
                super.onLayout(changed, l, t, r, b);
                Size s = size;
                if (s == null) {
                    return;
                }
                // The activity is landscape, so the upright preview is as wide as the sensor image.
                int w = r - l, h = b - t;
                float aspect = (float) Math.max(s.getWidth(), s.getHeight()) / Math.min(s.getWidth(), s.getHeight());
                int vw = w, vh = Math.round(w / aspect);
                if (vh > h) {
                    vh = h;
                    vw = Math.round(h * aspect);
                }
                int x = (w - vw) / 2, y = (h - vh) / 2;
                view.layout(x, y, x + vw, y + vh);
            }
        };
        stage.setBackgroundColor(Color.BLACK);
        view = new SurfaceView(this);
        view.getHolder().addCallback(this);
        stage.addView(view, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        status = new TextView(this);
        status.setTextColor(Color.WHITE);
        status.setTextSize(TypedValue.COMPLEX_UNIT_SP, 17);
        status.setBackgroundColor(0xAA000000);
        status.setPadding(dp(14), dp(8), dp(14), dp(8));
        FrameLayout.LayoutParams under = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM | Gravity.START);
        under.setMargins(dp(28), dp(20), dp(28), dp(20));
        stage.addView(status, under);

        LinearLayout bar = new LinearLayout(this);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.addView(button("Kamera", v -> switchCamera()));
        light = button("Işık", v -> toggleLight());
        bar.addView(light);
        bar.addView(button("Adres", v -> askAddress()));
        FrameLayout.LayoutParams top = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP | Gravity.END);
        top.setMargins(dp(28), dp(20), dp(28), dp(20));
        stage.addView(bar, top);
        setContentView(stage);
    }

    private Button button(String text, View.OnClickListener click) {
        Button b = new Button(this);
        b.setText(text);
        b.setAllCaps(false);
        b.setOnClickListener(click);
        return b;
    }

    private int dp(int value) {
        return Math.round(TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, value,
                getResources().getDisplayMetrics()));
    }

    @SuppressWarnings("deprecation")
    private void hideBars() {
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                | View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                | View.SYSTEM_UI_FLAG_LAYOUT_STABLE | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
    }

    @SuppressWarnings("deprecation")
    private void readRotation() {
        // Surface.ROTATION_0 .. ROTATION_270 are 0 .. 3.
        displayDegrees = getWindowManager().getDefaultDisplay().getRotation() * 90;
    }

    /** Clockwise degrees that make an encoded frame upright, as for a JPEG taken now. */
    private int rotation() {
        int d = displayDegrees;
        return cameraFront ? (sensorOrientation + d) % 360 : (sensorOrientation - d + 360) % 360;
    }

    private void wake() {
        // The screen stays on at normal brightness: some phones (Samsung) lock or stop the
        // camera when the app dims it, and a dark screen looks asleep.
        setBrightness(WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE);
        ui.removeCallbacks(dim);
        view.setKeepScreenOn(true);
    }

    private void setBrightness(float value) {
        WindowManager.LayoutParams params = getWindow().getAttributes();
        params.screenBrightness = value;
        getWindow().setAttributes(params);
    }

    private String describe() {
        if (!problem.isEmpty()) {
            return problem;
        }
        Link l = link;
        if (l == null) {
            return "Kamera başlatılıyor…";
        }
        String address = prefs.getString("adres", "");
        switch (l.state) {
            case "bağlı":
                return "Bağlandı · " + l.host + " · " + l.fps + " FPS"
                        + (restarts > 0 ? " · kamera " + restarts + " kez yeniden açıldı" : "");
            case "izin":
                return "Bilgisayarda ElFare'de \"İzin ver\"e bas";
            case "red":
                return "ElFare bağlantıyı reddetti";
            default:
                return address.isEmpty()
                        ? "ElFare aranıyor… Bilgisayar ve telefon aynı Wi-Fi'de olmalı."
                        : "ElFare'ye bağlanılıyor: " + address;
        }
    }

    // ---- Buttons ----

    private void switchCamera() {
        front = !front;
        torch = false;
        light.setText("Işık");
        prefs.edit().putBoolean("on_kamera", front).apply();
        stopAll();
        maybeStart();
    }

    private void toggleLight() {
        if (!flash) {
            return;
        }
        torch = !torch;
        light.setText(torch ? "Işık açık" : "Işık");
        Handler h = cameraHandler;
        if (h != null) {
            h.post(this::repeat);
        }
    }

    private void askAddress() {
        final EditText field = new EditText(this);
        field.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        field.setHint("Boş bırak: otomatik bul");
        field.setText(prefs.getString("adres", ""));
        new AlertDialog.Builder(this)
                .setTitle("ElFare bilgisayarının adresi")
                .setMessage("ElFare'nin Telefon menüsünde yazan adres, örneğin 192.168.1.23. "
                        + "Otomatik bulma çalışmıyorsa kullan.")
                .setView(field)
                .setPositiveButton("Kaydet", (dialog, which) -> {
                    prefs.edit().putString("adres", field.getText().toString().trim()).apply();
                    restartLink();
                })
                .setNegativeButton("Vazgeç", null)
                .show();
    }

    // ---- Start and stop ----

    @Override
    public void surfaceCreated(SurfaceHolder holder) {
        surfaceReady = true;
        maybeStart();
    }

    @Override
    public void surfaceChanged(SurfaceHolder holder, int format, int width, int height) {
        Size s = size;
        if (pendingOpen && s != null && width == s.getWidth() && height == s.getHeight()) {
            pendingOpen = false;
            openCamera();
        }
    }

    @Override
    public void surfaceDestroyed(SurfaceHolder holder) {
        surfaceReady = false;
        stopAll();
    }

    private void maybeStart() {
        if (running || !resumed || !surfaceReady
                || checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            return;
        }
        try {
            chooseCamera();
        } catch (Exception e) {
            problem = "Kamera bulunamadı";
            return;
        }
        problem = "";
        running = true;
        light.setEnabled(flash);
        stage.requestLayout();
        newLink();
        SurfaceHolder holder = view.getHolder();
        Rect frame = holder.getSurfaceFrame();
        if (frame.width() == size.getWidth() && frame.height() == size.getHeight()) {
            openCamera();
        } else {
            pendingOpen = true;
            holder.setFixedSize(size.getWidth(), size.getHeight());
        }
    }

    private void newLink() {
        Link fresh = new Link(this, prefs.getString("kimlik", "0"),
                Build.MANUFACTURER + " " + Build.MODEL, prefs.getString("adres", ""));
        byte[] config = lastConfig;
        if (config != null) {
            fresh.setConfig(config);
        }
        Link old = link;
        link = fresh;
        fresh.start();
        if (old != null) {
            old.stop();
        }
    }

    private void restartLink() {
        if (running) {
            newLink();
        }
    }

    private void stopAll() {
        pendingOpen = false;
        ui.removeCallbacks(watchdog);
        if (!running) {
            return;
        }
        running = false;
        Link l = link;
        link = null;
        if (l != null) {
            l.stop();
        }
        closeCamera();
    }

    /** Camera, session, pictures and their threads; the link to the computer is not touched. */
    private void closeCamera() {
        ui.removeCallbacks(watchdog);
        CameraCaptureSession s = session;
        session = null;
        if (s != null) {
            try {
                s.close();
            } catch (RuntimeException ignored) {
                // The camera is already gone.
            }
        }
        CameraDevice d = camera;
        camera = null;
        if (d != null) {
            d.close();
        }
        Thread t = drain;
        drain = null;
        if (t != null) {
            try {
                t.join(500);
            } catch (InterruptedException ignored) {
                // Go on releasing.
            }
        }
        MediaCodec e = encoder;
        encoder = null;
        if (e != null) {
            try {
                e.stop();
            } catch (RuntimeException ignored) {
                // Not started.
            }
            e.release();
        }
        encoderSurface = null;
        ImageReader r = reader;
        reader = null;
        if (r != null) {
            r.close();
        }
        HandlerThread jt = jpegThread;
        jpegThread = null;
        if (jt != null) {
            jt.quitSafely();
        }
        HandlerThread thread = cameraThread;
        cameraThread = null;
        cameraHandler = null;
        if (thread != null) {
            thread.quitSafely();
        }
        torch = false;
        light.setText("Işık");
    }

    private void fail(String text) {
        ui.post(() -> {
            problem = text;
            stopAll();
        });
    }

    // ---- Camera ----

    private void chooseCamera() throws Exception {
        CameraManager manager = (CameraManager) getSystemService(Context.CAMERA_SERVICE);
        String chosen = null, other = null;
        for (String id : manager.getCameraIdList()) {
            Integer facing = manager.getCameraCharacteristics(id).get(CameraCharacteristics.LENS_FACING);
            if (facing == null) {
                continue;
            }
            boolean isFront = facing == CameraCharacteristics.LENS_FACING_FRONT;
            if (isFront == front) {
                if (chosen == null) {
                    chosen = id;
                }
            } else if (other == null) {
                other = id;
            }
        }
        if (chosen == null) {
            // Only one kind of camera on this phone.
            chosen = other;
            front = !front;
        }
        if (chosen == null) {
            throw new IllegalStateException("no camera");
        }
        CameraCharacteristics c = manager.getCameraCharacteristics(chosen);
        cameraId = chosen;
        cameraFront = front;
        Integer orientation = c.get(CameraCharacteristics.SENSOR_ORIENTATION);
        sensorOrientation = orientation == null ? 90 : orientation;
        flash = Boolean.TRUE.equals(c.get(CameraCharacteristics.FLASH_INFO_AVAILABLE));
        continuousFocus = contains(c.get(CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES),
                CameraMetadata.CONTROL_AF_MODE_CONTINUOUS_VIDEO);
        StreamConfigurationMap map = c.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
        size = pickSize(map.getOutputSizes(ImageFormat.YUV_420_888), map.getOutputSizes(SurfaceHolder.class));
        long frame = map.getOutputMinFrameDuration(MediaCodec.class, size);
        fpsRange = pickRange(c.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES),
                frame <= 16_700_000L);
    }

    private static boolean contains(int[] values, int wanted) {
        if (values != null) {
            for (int v : values) {
                if (v == wanted) {
                    return true;
                }
            }
        }
        return false;
    }

    /** The size closest to 640x480, 4:3 like a webcam, that both outputs accept. */
    static Size pickSize(Size[] encoder, Size[] preview) {
        List<Size> shown = preview == null ? null : Arrays.asList(preview);
        Size best = null;
        long bestScore = Long.MAX_VALUE;
        for (Size s : encoder) {
            int w = s.getWidth(), h = s.getHeight();
            if ((shown != null && !shown.contains(s)) || w > 1920 || h > 1080) {
                continue;
            }
            long score = Math.abs((long) w * h - (long) WANT_WIDTH * WANT_HEIGHT);
            if (w * 3 != h * 4) {
                score += 10_000_000L;
            }
            if (w % 16 != 0 || h % 16 != 0) {
                score += 1_000_000L;
            }
            if (score < bestScore) {
                best = s;
                bestScore = score;
            }
        }
        return best != null ? best : encoder[0];
    }

    /** 60 FPS when the camera can, else a steady 30. */
    static Range<Integer> pickRange(Range<Integer>[] ranges, boolean can60) {
        if (ranges == null) {
            return null;
        }
        for (Range<Integer> r : ranges) {
            if (can60 && r.getLower() == 60 && r.getUpper() == 60) {
                return r;
            }
        }
        for (Range<Integer> r : ranges) {
            if (r.getLower() == 30 && r.getUpper() == 30) {
                return r;
            }
        }
        Range<Integer> best = null;
        for (Range<Integer> r : ranges) {
            if (r.getUpper() > 30) {
                continue;
            }
            if (best == null || r.getUpper() > best.getUpper()
                    || (r.getUpper().equals(best.getUpper()) && r.getLower() > best.getLower())) {
                best = r;
            }
        }
        return best;
    }

    private void openCamera() {
        if (!running) {
            return;
        }
        cameraThread = new HandlerThread("elfare-kamera");
        cameraThread.start();
        cameraHandler = new Handler(cameraThread.getLooper());
        int fps = fpsRange == null || level >= 2 ? 30 : fpsRange.getUpper();
        final int w = size.getWidth(), h = size.getHeight();
        try {
            // Every picture is its own JPEG: no video encoder, which stalled on some phones
            // (Samsung A04) and froze the camera with it.
            jpegThread = new HandlerThread("elfare-jpeg");
            jpegThread.start();
            reader = ImageReader.newInstance(w, h, ImageFormat.YUV_420_888, 3);
            reader.setOnImageAvailableListener(this::picture, new Handler(jpegThread.getLooper()));
            encoderSurface = reader.getSurface();
            openedAt = SystemClock.elapsedRealtime();
            lastImage = 0;
            ui.removeCallbacks(watchdog);
            ui.postDelayed(watchdog, 250);
            CameraManager manager = (CameraManager) getSystemService(Context.CAMERA_SERVICE);
            manager.openCamera(cameraId, deviceCallback, cameraHandler);
        } catch (Exception e) {
            problem = "Kamera açılamadı: " + e.getMessage();
            stopAll();
        }
    }

    private final CameraDevice.StateCallback deviceCallback = new CameraDevice.StateCallback() {
        @Override
        public void onOpened(CameraDevice device) {
            camera = device;
            if (!running) {
                camera = null;
                device.close();
                return;
            }
            try {
                device.createCaptureSession(Arrays.asList(view.getHolder().getSurface(), encoderSurface),
                        sessionCallback, cameraHandler);
            } catch (Exception e) {
                fail("Kamera başlatılamadı");
            }
        }

        @Override
        public void onDisconnected(CameraDevice device) {
            device.close();
            if (camera == device) {
                camera = null;
                fail("Kamerayı başka bir uygulama aldı");
            }
        }

        @Override
        public void onError(CameraDevice device, int error) {
            device.close();
            if (camera == device) {
                camera = null;
                fail("Kamera hatası (" + error + ")");
            }
        }
    };

    private final CameraCaptureSession.StateCallback sessionCallback = new CameraCaptureSession.StateCallback() {
        @Override
        public void onConfigured(CameraCaptureSession s) {
            session = s;
            if (!running) {
                session = null;
                s.close();
                return;
            }
            repeat();
        }

        @Override
        public void onConfigureFailed(CameraCaptureSession s) {
            fail("Kamera ayarlanamadı");
        }
    };

    /** The repeating request: preview and encoder, steady frame rate, no stabilisation delay. */
    private void repeat() {
        CameraDevice device = camera;
        CameraCaptureSession s = session;
        Surface target = encoderSurface;
        if (!running || device == null || s == null || target == null) {
            return;
        }
        try {
            CaptureRequest.Builder b = device.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
            b.addTarget(view.getHolder().getSurface());
            b.addTarget(target);
            b.set(CaptureRequest.CONTROL_MODE, CameraMetadata.CONTROL_MODE_AUTO);
            b.set(CaptureRequest.CONTROL_AE_MODE, CameraMetadata.CONTROL_AE_MODE_ON);
            if (fpsRange != null && level < 2) {
                b.set(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, fpsRange);
            }
            if (continuousFocus) {
                b.set(CaptureRequest.CONTROL_AF_MODE, CameraMetadata.CONTROL_AF_MODE_CONTINUOUS_VIDEO);
            }
            b.set(CaptureRequest.CONTROL_VIDEO_STABILIZATION_MODE,
                    CameraMetadata.CONTROL_VIDEO_STABILIZATION_MODE_OFF);
            b.set(CaptureRequest.FLASH_MODE,
                    torch && flash ? CameraMetadata.FLASH_MODE_TORCH : CameraMetadata.FLASH_MODE_OFF);
            s.setRepeatingRequest(b.build(), null, cameraHandler);
        } catch (Exception e) {
            fail("Kamera ayarlanamadı");
        }
    }

    // ---- Encoder ----

    private static MediaCodec createEncoder(int w, int h, int fps, boolean lowDelay) throws IOException {
        MediaCodec codec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC);
        try {
            codec.configure(format(codec, w, h, fps, lowDelay), null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
        } catch (RuntimeException e) {
            // Some encoders refuse one of the low-delay hints: the plain settings always work.
            codec.reset();
            codec.configure(format(codec, w, h, fps, false), null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
        }
        return codec;
    }

    private static MediaFormat format(MediaCodec codec, int w, int h, int fps, boolean lowDelay) {
        MediaFormat f = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, w, h);
        f.setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface);
        // Small enough to leave the Wi-Fi to the game stream.
        f.setInteger(MediaFormat.KEY_BIT_RATE, fps >= 50 ? 4_000_000 : 3_000_000);
        f.setInteger(MediaFormat.KEY_FRAME_RATE, fps);
        f.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1);
        if (!lowDelay) {
            return f;
        }
        f.setInteger(MediaFormat.KEY_PRIORITY, 0);
        if (Build.VERSION.SDK_INT >= 29) {
            f.setInteger(MediaFormat.KEY_MAX_B_FRAMES, 0);
        }
        if (Build.VERSION.SDK_INT >= 30) {
            f.setInteger(MediaFormat.KEY_LATENCY, 1);
        }
        try {
            MediaCodecInfo.CodecCapabilities caps =
                    codec.getCodecInfo().getCapabilitiesForType(MediaFormat.MIMETYPE_VIDEO_AVC);
            for (MediaCodecInfo.CodecProfileLevel p : caps.profileLevels) {
                if (p.profile == MediaCodecInfo.CodecProfileLevel.AVCProfileBaseline) {
                    // Baseline has no B-frames, so no frame waits for a later one.
                    f.setInteger(MediaFormat.KEY_PROFILE, p.profile);
                    f.setInteger(MediaFormat.KEY_LEVEL, p.level);
                    break;
                }
            }
            if (caps.getEncoderCapabilities().isBitrateModeSupported(
                    MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_CBR)) {
                f.setInteger(MediaFormat.KEY_BITRATE_MODE, MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_CBR);
            }
        } catch (RuntimeException ignored) {
            // Keep the hints set so far.
        }
        return f;
    }

    private void drain(MediaCodec codec, int w, int h) {
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        while (running) {
            int index;
            try {
                index = codec.dequeueOutputBuffer(info, 20000);
                if (index == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    MediaFormat out = codec.getOutputFormat();
                    byte[] config = concat(csd(out, "csd-0"), csd(out, "csd-1"));
                    if (config.length > 0) {
                        config(config);
                    }
                    continue;
                }
                if (index < 0) {
                    continue;
                }
                lastOutput = SystemClock.elapsedRealtime();
                ByteBuffer buffer = codec.getOutputBuffer(index);
                if (buffer != null && info.size > 0) {
                    byte[] data = new byte[info.size];
                    buffer.position(info.offset);
                    buffer.limit(info.offset + info.size);
                    buffer.get(data);
                    if ((info.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0) {
                        config(data);
                    } else {
                        Link l = link;
                        if (l != null) {
                            l.frame(data, (info.flags & MediaCodec.BUFFER_FLAG_KEY_FRAME) != 0,
                                    info.presentationTimeUs, rotation(), w, h);
                        }
                    }
                }
                codec.releaseOutputBuffer(index, false);
            } catch (IllegalStateException e) {
                return;
            }
        }
    }

    /** The newest camera picture, as JPEG to the computer. Older waiting pictures are skipped. */
    private void picture(ImageReader r) {
        Image image;
        try {
            image = r.acquireLatestImage();
        } catch (IllegalStateException e) {
            return;
        }
        if (image == null) {
            return;
        }
        images++;
        lastImage = SystemClock.elapsedRealtime();
        Link l = link;
        int mode = l == null ? Link.SKIP : l.pictureMode();
        int w, h;
        long pts;
        byte[] nv21;
        try {
            if (mode == Link.SKIP) {
                return;
            }
            w = image.getWidth();
            h = image.getHeight();
            pts = image.getTimestamp() / 1000;
            if (mode == Link.PEDAL && w > PEDAL_WIDTH) {
                h = Math.max(2, (h * PEDAL_WIDTH / w) & ~1);
                w = PEDAL_WIDTH;
            }
            nv21 = nv21(image, w, h);
        } catch (RuntimeException e) {
            return;
        } finally {
            image.close();
        }
        ByteArrayOutputStream out = new ByteArrayOutputStream(mode == Link.PEDAL ? 4096 : 64 * 1024);
        YuvImage yuv = new YuvImage(nv21, ImageFormat.NV21, w, h, null);
        if (yuv.compressToJpeg(new Rect(0, 0, w, h), QUALITY, out)) {
            l.jpeg(mode, out.toByteArray(), pts, rotation(), w, h);
        }
    }

    /** YUV_420_888 with any row and pixel strides to NV21 (Y, then V U interleaved). */
    static byte[] nv21(Image image, int w, int h) {
        int width = image.getWidth(), height = image.getHeight();
        byte[] out = new byte[w * h * 3 / 2];
        Image.Plane[] planes = image.getPlanes();
        ByteBuffer y = planes[0].getBuffer();
        int yStride = planes[0].getRowStride(), pos = 0;
        boolean small = w != width || h != height;
        if (small) {
            // Average the luminance over each block before compression. This
            // keeps sensor noise and fine floor patterns out of the pedal masks.
            byte[] line = new byte[width];
            int[] sums = new int[w];
            for (int row = 0; row < h; row++) {
                int top = row * height / h, bottom = (row + 1) * height / h;
                Arrays.fill(sums, 0);
                for (int sy = top; sy < bottom; sy++) {
                    y.position(sy * yStride);
                    y.get(line);
                    for (int col = 0, sx = 0; col < w; col++) {
                        int end = (col + 1) * width / w;
                        while (sx < end) {
                            sums[col] += line[sx++] & 255;
                        }
                    }
                }
                for (int col = 0; col < w; col++) {
                    int area = (bottom - top) * ((col + 1) * width / w - col * width / w);
                    out[pos++] = (byte) ((sums[col] + area / 2) / area);
                }
            }
        } else {
            for (int row = 0; row < h; row++) {
                y.position(row * yStride);
                y.get(out, pos, w);
                pos += w;
            }
        }
        ByteBuffer u = planes[1].getBuffer(), v = planes[2].getBuffer();
        int uRow = planes[1].getRowStride(), uPix = planes[1].getPixelStride();
        int vRow = planes[2].getRowStride(), vPix = planes[2].getPixelStride();
        for (int row = 0; row < h / 2; row++) {
            int sy = small ? (2 * row + 1) * height / (2 * h) : row;
            for (int col = 0; col < w / 2; col++) {
                int sx = small ? (2 * col + 1) * width / (2 * w) : col;
                out[pos++] = v.get(sy * vRow + sx * vPix);
                out[pos++] = u.get(sy * uRow + sx * uPix);
            }
        }
        return out;
    }

    private void config(byte[] data) {
        lastConfig = data;
        Link l = link;
        if (l != null) {
            l.setConfig(data);
        }
    }

    private static byte[] csd(MediaFormat format, String key) {
        ByteBuffer b = format.containsKey(key) ? format.getByteBuffer(key) : null;
        if (b == null) {
            return new byte[0];
        }
        byte[] out = new byte[b.remaining()];
        b.duplicate().get(out);
        return out;
    }

    private static byte[] concat(byte[] a, byte[] b) {
        byte[] out = Arrays.copyOf(a, a.length + b.length);
        System.arraycopy(b, 0, out, a.length, b.length);
        return out;
    }

    @Override
    public void onKeyFrameNeeded() {
        MediaCodec codec = encoder;
        if (codec == null) {
            return;
        }
        Bundle request = new Bundle();
        request.putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0);
        try {
            codec.setParameters(request);
        } catch (IllegalStateException ignored) {
            // The encoder is stopping.
        }
    }
}
