package app.grapheneos.camera.capturer;

import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.util.Arrays;
import java.util.Locale;
import java.util.Random;
import javax.imageio.IIOImage;
import javax.imageio.ImageIO;
import javax.imageio.ImageWriteParam;
import javax.imageio.ImageWriter;
import javax.imageio.stream.MemoryCacheImageOutputStream;

/** Desktop ImageIO regression experiment. Generated pixels only, no Android codec or images. */
public final class BurstJpegTest {
    private static final int W = 512;
    private static final int H = 320;
    private static final int RUNS = 3;
    private static int regressions;

    private record Scene(String name, int noise, int shiftX, int shiftY, int exposure,
                         boolean moving, boolean expected) {}

    private static void check(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }

    private static boolean subject(int x, int y, int start) {
        return y >= 112 && y < 176 && x >= start && x < start + 48;
    }

    // Uneven dark surfaces with unaligned edges, saturated stripes and fine texture.
    private static int[] render(Scene s, boolean second, int seed) {
        int[] result = new int[W * H];
        Random rng = new Random(seed);
        for (int y = 0; y < H; y++) {
            for (int x = 0; x < W; x++) {
                int u = x - (second ? s.shiftX : 0);
                int v = y - (second ? s.shiftY : 0);
                int hash = Math.floorDiv(u, 13) * 717341 + Math.floorDiv(v, 19) * 991;
                hash = (hash ^ hash >>> 7) * 83492791;
                int base = 34 + (hash >>> 26) + ((u + 3 * v) & 15);
                if (v > 215 && u < 170) base = 55 + u / 12;
                if (u > 360 && v > 95 && (u % 7 == 1 || v % 11 == 2)) base += 52;
                int r = base + (hash & 15), g = base, b = base + (v & 15);
                if (v < 70 && u > 100 && u % 23 < 8) {
                    r = 168;
                    b = 40;
                }
                if (s.moving && subject(u, v, second ? 224 : 96)) {
                    r = 205;
                    g = 35;
                    b = 52;
                }
                int n = second ? s.exposure : 0;
                if (seed != 0) n += rng.nextInt(2 * s.noise + 1) - s.noise;
                result[y * W + x] = 0xff000000 | (r + n) << 16 | (g + n) << 8 | (b + n);
            }
        }
        return result;
    }

    private static int[] roundTrip(int[] pixels, int quality) throws IOException {
        BufferedImage rgb = new BufferedImage(W, H, BufferedImage.TYPE_INT_RGB);
        rgb.setRGB(0, 0, W, H, pixels, 0, W);
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        ImageWriter writer = ImageIO.getImageWritersByFormatName("JPEG").next();
        try (MemoryCacheImageOutputStream out = new MemoryCacheImageOutputStream(bytes)) {
            writer.setOutput(out);
            ImageWriteParam param = writer.getDefaultWriteParam();
            param.setCompressionMode(ImageWriteParam.MODE_EXPLICIT);
            param.setCompressionQuality(quality / 100f);
            writer.write(null, new IIOImage(rgb, null, null), param);
        } finally {
            writer.dispose();
        }
        BufferedImage decoded = ImageIO.read(new ByteArrayInputStream(bytes.toByteArray()));
        check(decoded != null && decoded.getWidth() == W && decoded.getHeight() == H, "decode");
        return decoded.getRGB(0, 0, W, H, null, 0, W);
    }

    private static int luma(int rgb) {
        return (77 * (rgb >> 16 & 255) + 150 * (rgb >> 8 & 255) + 29 * (rgb & 255)) >> 8;
    }

    private static final class Metrics {
        private long squared, lumaSquared, bias, pixels;
        private long ideal, projection;

        // Signed contrast projected onto real edges. Noise alone cannot boost the
        // metric systematically as it can with total absolute gradient energy.
        private void edge(int truth, int measured) {
            if (Math.abs(truth) < 24) return;
            ideal += truth * truth;
            projection += measured * truth;
        }

        void add(int[] pixelsIn, int[] truth) {
            for (int i = 0; i < truth.length; i++) {
                int a = pixelsIn[i], b = truth[i];
                for (int shift = 0; shift <= 16; shift += 8) {
                    int diff = (a >> shift & 255) - (b >> shift & 255);
                    squared += diff * diff;
                }
                int observed = luma(a), target = luma(b);
                int diff = observed - target;
                lumaSquared += diff * diff;
                bias += diff;
                pixels++;
                if (i % W > 0) edge(target - luma(truth[i - 1]), observed - luma(pixelsIn[i - 1]));
                if (i >= W) edge(target - luma(truth[i - W]), observed - luma(pixelsIn[i - W]));
            }
        }

        double rgb() { return Math.sqrt(squared / (3.0 * pixels)); }
        double y() { return Math.sqrt((double) lumaSquared / pixels); }
        double detail() { return 100.0 * projection / ideal; }
        double mean() { return (double) bias / pixels; }
    }

    private static void trial(Scene scene, int quality) throws IOException {
        int[] truth = render(scene, false, 0);
        int outputQuality = Math.max(95, quality);
        Metrics first = new Metrics(), control = new Metrics(), raw = new Metrics(), end = new Metrics();
        int vetoChanges = 0, finalChanges = 0;
        for (int run = 0; run < RUNS; run++) {
            int[] a = roundTrip(render(scene, false, 121 + run), quality);
            int[] b = roundTrip(render(scene, true, 489 + run), quality);
            int[] original = a.clone(), other = b.clone();
            boolean accepted = BurstFusion.mergeForJpeg(a, b, W, H);
            String name = scene.name + " q" + quality + " run" + run;
            check(Arrays.equals(other, b), name + " secondary mutated");
            check(accepted == scene.expected, name + " unexpected acceptance=" + accepted);
            if (!accepted) {
                check(Arrays.equals(original, a), name + " rejected reference mutated");
                continue; // The caller keeps the original JPEG, with no second encoding.
            }
            int[] recompressed = roundTrip(original, outputQuality);
            int[] saved = roundTrip(a, outputQuality);
            first.add(original, truth);
            control.add(recompressed, truth);
            raw.add(a, truth);
            end.add(saved, truth);
            if (scene.moving) {
                for (int i = 0; i < a.length; i++) {
                    if (!subject(i % W, i / W, 96) && !subject(i % W, i / W, 224)) continue;
                    if (a[i] != original[i]) vetoChanges++;
                    if (saved[i] != recompressed[i]) finalChanges++;
                }
            }
        }
        if (!scene.expected) {
            System.out.printf("%-12s %d rejected %d/%d unchanged%n", scene.name, quality, RUNS, RUNS);
            return;
        }
        check(vetoChanges == 0, "motion footprint blended");
        boolean loss = end.rgb() > first.rgb() || end.y() > first.y() || end.detail() < first.detail() - 0.5;
        if (loss) regressions++;
        System.out.printf(Locale.ROOT,
                "%-12s %3d/%d %7.3f %7.3f %7.3f %7.3f   %6.3f %6.3f  %6.2f %6.2f  %+6.3f %s%n",
                scene.name, quality, outputQuality, first.rgb(), control.rgb(), raw.rgb(), end.rgb(),
                first.y(), end.y(), first.detail(), end.detail(), end.mean() - first.mean(),
                loss ? "WARN" : "");
        if (scene.moving) {
            System.out.printf("  moving footprints changed pre-encode=%d vs re-encode control=%d%n",
                    vetoChanges, finalChanges);
        }
        if (scene.name.equals("noisy") && quality >= 95) {
            check(end.rgb() < first.rgb() && end.y() < first.y(), "noisy regression");
            check(end.detail() > first.detail() - 2, "noisy edge degradation");
        }
    }

    public static void main(String[] args) throws IOException {
        ImageIO.setUseCache(false);
        Scene[] scenes = {
            new Scene("noisy", 9, 0, 0, 0, false, true),
            new Scene("shift", 9, 5, -3, 0, false, true),
            new Scene("low-noise", 1, 0, 0, 0, false, false),
            new Scene("clean", 0, 0, 0, 0, false, false),
            new Scene("motion", 7, 0, 0, 0, true, true),
            new Scene("drift", 1, 0, 0, 3, false, false),
            new Scene("exposure", 3, 0, 0, 10, false, false),
            new Scene("large-shift", 3, 35, 0, 0, false, false),
        };
        System.out.println("Desktop ImageIO, 512x320, pooled over " + RUNS + " seed pairs");
        System.out.println("scene        qin/out  RGBorig   ctrl   merge   saved    Yorig  saved   edge%   saved   dBias");
        for (int q : new int[] {90, 95, 100}) {
            for (Scene scene : scenes) trial(scene, q);
        }
        check(regressions == 0, "JPEG quality regression"); System.out.printf("PASS behavior. Quality warnings=%d%n", regressions);
    }
}
