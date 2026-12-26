package local.elfare.kamera;

import android.os.SystemClock;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * Finds ElFare on the local network and streams encoded camera frames to it.
 *
 * Protocol v1, all numbers big-endian:
 *   phone -> PC   "ELFARE-KAMERA 1 <id> <model>\n"
 *   PC -> phone   "OK\n", "BEKLE\n" (the user is asked first) or "RED\n"
 *   phone -> PC   packets: type u8 (1 codec config, 2 frame, 3 JPEG), flags u8 (bit0 key frame),
 *                 rotation u16 (clockwise degrees that make the image upright),
 *                 width u16, height u16, pts i64 (microseconds), length u32, then data
 *   PC -> phone   'P' requests one small JPEG over TCP. 'M' resumes full-size UDP pictures.
 *                 'K' asks for a key frame on the legacy video stream.
 * One Link serves one start of the camera; stop() ends it for good.
 */
final class Link {
    interface Listener {
        void onKeyFrameNeeded();
    }

    static final int PORT = 47800;
    static final int HEADER = 20;
    /** Frames waiting for the network. More means Wi-Fi is too slow: drop, restart at a key frame. */
    static final int BACKLOG = 4;

    private final Listener listener;
    private final String id;
    private final String model;
    private final String manual;
    private final Object lock = new Object();
    private final ArrayDeque<byte[]> queue = new ArrayDeque<>();

    private volatile boolean running;
    private Thread thread;
    private Socket socket;
    private OutputStream out;
    private boolean waitKey = true;
    private byte[] config;

    // Only a fresh camera frame taken after a request can answer it.
    static final int SKIP = 0, FULL = 1, PEDAL = 2;
    private boolean pedal, requested;
    private static final long REPLY_TIMEOUT = 900;

    // Pictures go over UDP: a lost piece costs one picture, never the 15-20 s stall that
    // TCP's retry timer caused on a Wi-Fi that drops packets. The next picture leaves when
    // the computer acknowledges the last one, or after ACK_WAIT: never more than Wi-Fi carries.
    static final int PIECE_DATA = 1200;
    static final long ACK_WAIT = 80;
    private byte[] latest;
    private int latestRotation, latestWidth, latestHeight;
    private volatile int sentNumber;
    private byte[] sentData;
    private int sentRotation, sentWidth, sentHeight;
    private boolean acked = true;
    private volatile DatagramSocket pictureSocket;
    private volatile int delivered;
    private long sentAt;

    volatile String state = "aranıyor";    // aranıyor, izin, bağlı, red
    volatile String host = "";
    private int counted;
    private long countFrom;
    volatile int fps;

    Link(Listener listener, String id, String model, String manual) {
        this.listener = listener;
        this.id = id;
        this.model = model.replace('\n', ' ').trim();
        this.manual = manual == null ? "" : manual.trim();
    }

    void start() {
        running = true;
        thread = new Thread(this::loop, "elfare-baglanti");
        thread.start();
    }

    void stop() {
        running = false;
        closeSocket();
        if (thread != null) {
            thread.interrupt();
        }
    }

    /** SPS and PPS from the encoder. Sent again before every key frame that follows a gap. */
    void setConfig(byte[] data) {
        synchronized (lock) {
            config = data;
            waitKey = true;
        }
        listener.onKeyFrameNeeded();
    }

    void frame(byte[] data, boolean key, long pts, int rotation, int width, int height) {
        long now = SystemClock.elapsedRealtime();
        counted++;
        if (now - countFrom >= 1000) {
            fps = (int) Math.round(counted * 1000.0 / Math.max(1, now - countFrom));
            counted = 0;
            countFrom = now;
        }
        boolean askKey = false;
        synchronized (lock) {
            if (out == null) {
                return;
            }
            if (waitKey) {
                if (!key) {
                    return;
                }
                waitKey = false;
                if (config != null) {
                    queue.add(packet(1, 0, rotation, width, height, pts, config));
                }
            }
            if (queue.size() >= BACKLOG) {
                queue.clear();
                waitKey = true;
                askKey = true;
            } else {
                queue.add(packet(2, key ? 1 : 0, rotation, width, height, pts, data));
                lock.notifyAll();
            }
        }
        if (askKey) {
            listener.onKeyFrameNeeded();
        }
    }

    int pictureMode() {
        synchronized (lock) {
            if (out == null) {
                return SKIP;
            }
            return !pedal ? FULL : requested ? PEDAL : SKIP;
        }
    }

    void jpeg(int mode, byte[] data, long pts, int rotation, int width, int height) {
        synchronized (lock) {
            if (mode == SKIP || mode != pictureMode()) {
                return; // Role or connection changed during compression.
            }
            if (pedal) {
                requested = false;
                sentNumber++;
                sentAt = SystemClock.elapsedRealtime();
                queue.add(packet(3, 0, rotation, width, height, pts, data));
                lock.notifyAll();
                return;
            }
            latest = data;
            latestRotation = rotation;
            latestWidth = width;
            latestHeight = height;
            lock.notifyAll();
        }
    }

    private void selectStream(boolean small) {
        synchronized (lock) {
            if (small && pedal && !requested) {
                countDelivered(); // A new request acknowledges the last reply.
            }
            pedal = requested = small;
            latest = sentData = null;
            acked = true;
            queue.clear();
            lock.notifyAll();
        }
    }

    /** A line about the camera for the computer's log. */
    void report(String text) {
        DatagramSocket d = pictureSocket;
        if (d == null) {
            return;
        }
        String line = text + " gonderilen=" + sentNumber + " ulasan=" + delivered;
        byte[] body = line.getBytes(StandardCharsets.UTF_8);
        ByteBuffer b = ByteBuffer.allocate(4 + Math.min(body.length, 400));
        b.put((byte) 'E').put((byte) 'F').put((byte) 'S').put((byte) '1').put(body, 0, Math.min(body.length, 400));
        new Thread(() -> {
            try {
                d.send(new DatagramPacket(b.array(), b.position()));
            } catch (IOException ignored) {
                // Only a report.
            }
        }, "elfare-rapor").start();
    }

    /** Pictures that reached the computer, per second: what the status line shows. */
    private void countDelivered() {
        delivered++;
        long now = SystemClock.elapsedRealtime();
        counted++;
        if (now - countFrom >= 1000) {
            fps = (int) Math.round(counted * 1000.0 / Math.max(1, now - countFrom));
            counted = 0;
            countFrom = now;
        }
    }

    private void sendPictures(OutputStream o, DatagramSocket d) {
        try {
            while (running) {
                byte[] data;
                int rotation, width, height, number;
                synchronized (lock) {
                    while (running && out == o) {
                        long waited = SystemClock.elapsedRealtime() - sentAt;
                        if (latest != null && (acked || waited >= ACK_WAIT)) {
                            break;
                        }
                        lock.wait(latest == null ? 500 : Math.max(1, ACK_WAIT - waited));
                    }
                    if (!running || out != o) {
                        return;
                    }
                    data = latest;
                    latest = null;
                    rotation = latestRotation;
                    width = latestWidth;
                    height = latestHeight;
                    number = ++sentNumber;
                    sentData = data;
                    sentRotation = rotation;
                    sentWidth = width;
                    sentHeight = height;
                    acked = false;
                    sentAt = SystemClock.elapsedRealtime();
                }
                int count = (data.length + PIECE_DATA - 1) / PIECE_DATA;
                for (int i = 0; i < count; i++) {
                    sendPiece(d, data, number, i, rotation, width, height);
                }
            }
        } catch (IOException e) {
            // Never leave a dead sender behind a connection that still looks live.
            synchronized (lock) {
                if (out == o) {
                    closeSocket();
                }
            }
        } catch (InterruptedException ignored) {
            // The connection ended.
        }
    }

    private static void sendPiece(DatagramSocket d, byte[] data, int number, int i,
                                  int rotation, int width, int height) throws IOException {
        int count = (data.length + PIECE_DATA - 1) / PIECE_DATA;
        int offset = i * PIECE_DATA, length = Math.min(PIECE_DATA, data.length - offset);
        ByteBuffer b = ByteBuffer.allocate(18 + length);
        b.put((byte) 'E').put((byte) 'F').put((byte) 'P').put((byte) '1').putInt(number)
                .putShort((short) i).putShort((short) count).putShort((short) rotation)
                .putShort((short) width).putShort((short) height).put(data, offset, length);
        d.send(new DatagramPacket(b.array(), b.position()));
    }

    private void readAcks(DatagramSocket d) {
        byte[] buffer = new byte[1100];
        DatagramPacket p = new DatagramPacket(buffer, buffer.length);
        try {
            while (running) {
                p.setLength(buffer.length);
                d.receive(p);
                if (p.getLength() >= 10 && buffer[0] == 'E' && buffer[1] == 'F' && buffer[2] == 'N'
                        && buffer[3] == '1') {
                    // The computer misses some pieces of the current picture: send only those.
                    ByteBuffer m = ByteBuffer.wrap(buffer, 0, p.getLength());
                    m.position(4);
                    int number = m.getInt(), n = m.getShort() & 0xffff;
                    byte[] data;
                    int rotation, width, height;
                    synchronized (lock) {
                        if (number != sentNumber || acked || sentData == null) {
                            continue;
                        }
                        data = sentData;
                        rotation = sentRotation;
                        width = sentWidth;
                        height = sentHeight;
                        sentAt = SystemClock.elapsedRealtime();
                    }
                    int count = (data.length + PIECE_DATA - 1) / PIECE_DATA;
                    for (int k = 0; k < n && m.remaining() >= 2; k++) {
                        int i = m.getShort() & 0xffff;
                        if (i < count) {
                            sendPiece(d, data, number, i, rotation, width, height);
                        }
                    }
                } else if (p.getLength() == 8 && buffer[0] == 'E' && buffer[1] == 'F' && buffer[2] == 'A'
                        && buffer[3] == '1') {
                    int number = ByteBuffer.wrap(buffer, 4, 4).getInt();
                    synchronized (lock) {
                        if (number == sentNumber && !acked) {
                            acked = true;
                            countDelivered();
                            lock.notifyAll();
                        }
                    }
                }
            }
        } catch (IOException e) {
            // Closed with the connection.
        }
    }

    static byte[] packet(int type, int flags, int rotation, int width, int height, long pts, byte[] data) {
        ByteBuffer b = ByteBuffer.allocate(HEADER + data.length);   // big-endian by default
        b.put((byte) type).put((byte) flags).putShort((short) rotation)
                .putShort((short) width).putShort((short) height).putLong(pts).putInt(data.length).put(data);
        return b.array();
    }

    private void loop() {
        while (running) {
            try {
                InetSocketAddress target = manual.isEmpty() ? discover() : new InetSocketAddress(manual, PORT);
                if (target != null && running) {
                    session(target);
                }
            } catch (Exception ignored) {
                // Back to searching.
            }
            closeSocket();
            if (running && !manual.isEmpty()) {
                state = "aranıyor";
                pause(1000);
            }
        }
    }

    private InetSocketAddress discover() throws IOException {
        state = "aranıyor";
        try (DatagramSocket udp = new DatagramSocket()) {
            udp.setBroadcast(true);
            udp.setSoTimeout(1000);
            byte[] ask = "ELFARE?".getBytes(StandardCharsets.US_ASCII);
            for (InetAddress target : broadcastTargets()) {
                try {
                    udp.send(new DatagramPacket(ask, ask.length, target, PORT));
                } catch (IOException ignored) {
                    // No route on this interface.
                }
            }
            byte[] buffer = new byte[256];
            long until = SystemClock.elapsedRealtime() + 1000;
            while (running && SystemClock.elapsedRealtime() < until) {
                DatagramPacket reply = new DatagramPacket(buffer, buffer.length);
                try {
                    udp.receive(reply);
                } catch (SocketTimeoutException e) {
                    return null;
                }
                String text = new String(reply.getData(), 0, reply.getLength(), StandardCharsets.UTF_8).trim();
                String[] parts = text.split(" ", 3);
                if (parts.length >= 2 && parts[0].equals("ELFARE")) {
                    try {
                        int port = Integer.parseInt(parts[1]);
                        host = parts.length > 2 ? parts[2] : reply.getAddress().getHostAddress();
                        return new InetSocketAddress(reply.getAddress(), port);
                    } catch (NumberFormatException ignored) {
                        // Not ours.
                    }
                }
            }
        }
        return null;
    }

    private static List<InetAddress> broadcastTargets() {
        List<InetAddress> targets = new ArrayList<>();
        try {
            targets.add(InetAddress.getByName("255.255.255.255"));
            for (NetworkInterface face : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!face.isUp() || face.isLoopback()) {
                    continue;
                }
                for (InterfaceAddress address : face.getInterfaceAddresses()) {
                    InetAddress broadcast = address.getBroadcast();
                    if (broadcast != null && !targets.contains(broadcast)) {
                        targets.add(broadcast);
                    }
                }
            }
        } catch (IOException ignored) {
            // Keep what was found.
        }
        return targets;
    }

    private void session(InetSocketAddress target) throws IOException {
        Socket s = new Socket();
        s.setTcpNoDelay(true);
        // A small buffer keeps the delay low: old frames do not pile up in the kernel.
        s.setSendBufferSize(32 * 1024);
        synchronized (lock) {
            socket = s;
        }
        s.connect(target, 3000);
        if (host.isEmpty()) {
            host = target.getAddress().getHostAddress();
        }
        OutputStream o = s.getOutputStream();
        InputStream in = s.getInputStream();
        o.write(("ELFARE-KAMERA 1 " + id + " " + model + "\n").getBytes(StandardCharsets.UTF_8));
        o.flush();
        String reply = readLine(in);
        if ("BEKLE".equals(reply)) {
            state = "izin";
            reply = readLine(in);
        }
        if (!"OK".equals(reply)) {
            state = "red";
            pause(5000);
            return;
        }
        // Read the role before making the link visible to the camera thread.
        // Older PCs send just OK and expect the original full-size stream.
        int initial;
        s.setSoTimeout(150);
        try {
            initial = in.read();
            if (initial < 0) {
                return;
            }
        } catch (SocketTimeoutException legacy) {
            initial = 'M';
        }
        s.setSoTimeout(400);
        DatagramSocket d = new DatagramSocket();
        d.connect(target.getAddress(), target.getPort());
        synchronized (lock) {
            queue.clear();
            waitKey = true;
            pedal = requested = initial == 'P';
            latest = null;
            acked = true;
            sentNumber = delivered = counted = fps = 0;
            countFrom = SystemClock.elapsedRealtime();
            out = o;
        }
        state = "bağlı";
        listener.onKeyFrameNeeded();
        Thread writer = new Thread(() -> write(s, o), "elfare-yazici");
        writer.start();
        pictureSocket = d;
        Thread pictures = new Thread(() -> sendPictures(o, d), "elfare-resim");
        pictures.start();
        Thread acks = new Thread(() -> readAcks(d), "elfare-onay");
        acks.start();
        try {
            while (running) {
                int b;
                try {
                    b = in.read();
                } catch (SocketTimeoutException e) {
                    synchronized (lock) {
                        if (pedal && !requested && SystemClock.elapsedRealtime() - sentAt > REPLY_TIMEOUT) {
                            throw e; // Reconnect instead of waiting out TCP retries.
                        }
                    }
                    continue;
                }
                if (b < 0) {
                    break;
                }
                if (b == 'P' || b == 'M') {
                    selectStream(b == 'P');
                } else if (b == 'K') {
                    synchronized (lock) {
                        waitKey = true;
                    }
                    listener.onKeyFrameNeeded();
                }
            }
        } finally {
            synchronized (lock) {
                out = null;
                queue.clear();
                lock.notifyAll();
            }
            writer.interrupt();
            pictureSocket = null;
            d.close();
            pictures.interrupt();
        }
    }

    private void write(Socket s, OutputStream o) {
        try {
            while (running) {
                byte[] packet;
                synchronized (lock) {
                    while (running && out == o && queue.isEmpty()) {
                        lock.wait(500);
                    }
                    if (!running || out != o) {
                        return;
                    }
                    packet = queue.poll();
                }
                o.write(packet);
                o.flush();
            }
        } catch (IOException e) {
            try {
                s.close(); // Only this session, never a newer one.
            } catch (IOException ignored) {
            }
        } catch (InterruptedException ignored) {
            // Session ended.
        }
    }

    private static String readLine(InputStream in) throws IOException {
        StringBuilder line = new StringBuilder();
        while (line.length() < 64) {
            int b = in.read();
            if (b < 0) {
                throw new IOException("bağlantı kapandı");
            }
            if (b == '\n') {
                break;
            }
            line.append((char) b);
        }
        return line.toString().trim();
    }

    private void closeSocket() {
        Socket s;
        synchronized (lock) {
            s = socket;
            socket = null;
            out = null;
            queue.clear();
            lock.notifyAll();
        }
        if (s != null) {
            try {
                s.close();
            } catch (IOException ignored) {
                // Already closed.
            }
        }
    }

    private void pause(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException ignored) {
            // stop() interrupts the wait.
        }
    }
}
