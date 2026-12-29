package app.grapheneos.camera.capturer;

import java.util.Arrays;
import java.util.Random;

/** Synthetic scenes only. Assertions are active regardless of JVM flags. */
public final class BurstFusionTest {
    private static int checks;

    private static void check(boolean value, String name) {
        if (!value) throw new AssertionError(name);
        checks++;
    }

    private static int rgb(int r, int g, int b) {
        return 0xff000000 | r << 16 | g << 8 | b;
    }

    private static int[] scene(int w, int h, int dx, int dy, int seed, int exposure) {
        Random rng = new Random(seed);
        int[] result = new int[w * h];
        for (int y = 0; y < h; y++) {
            for (int x = 0; x < w; x++) {
                int u = x - dx, v = y - dy;
                int hash = (u >> 3) * 717341 + (v >> 3) * 991;
                hash = (hash ^ hash >>> 7) * 83492791;
                int base = 24 + exposure + (hash >>> 26) + ((u + 3 * v) & 15);
                int noise = seed == 0 ? 0 : rng.nextInt(19) - 9;
                int value = base + noise;
                result[y * w + x] = rgb(value + (u & 7), value, value + (v & 15));
            }
        }
        return result;
    }

    private static double rmse(int[] source, int[] truth) {
        double sum = 0;
        for (int i = 0; i < source.length; i++) {
            for (int shift = 0; shift <= 16; shift += 8) {
                int d = ((source[i] >> shift) & 255) - ((truth[i] >> shift) & 255);
                sum += d * d;
            }
        }
        return Math.sqrt(sum / (3 * source.length));
    }

    private static void noisyPair(int w, int h, int dx, int dy) {
        int[] truth = scene(w, h, 0, 0, 0, 0);
        int[] a = scene(w, h, 0, 0, 17, 0);
        int[] b = scene(w, h, dx, dy, 29, 0);
        int[] copy = b.clone();
        double before = rmse(a, truth);
        long start = System.nanoTime();
        check(BurstFusion.merge(a, b, w, h), "accept translation " + dx + "," + dy);
        long elapsed = System.nanoTime() - start;
        check(Arrays.equals(copy, b), "second input unchanged");
        double after = rmse(a, truth);
        check(after < before * 0.84, "noise reduction");
        long bias = 0;
        for (int i = 0; i < a.length; i++) {
            bias += (a[i] & 255) - (truth[i] & 255);
            if ((a[i] >>> 24) != 255) throw new AssertionError("alpha");
        }
        check(Math.abs(bias) < a.length / 10, "mean brightness");
        System.out.printf("%dx%d offset (%d,%d) RGB RMSE %.3f -> %.3f bias %.3f %.1f ms%n",
                w, h, dx, dy, before, after, (double) bias / a.length, elapsed / 1e6);
    }

    private static void reject(String reason, int[] a, int[] b, int w, int h) {
        int[] left = a.clone(), right = b.clone();
        check(!BurstFusion.merge(a, b, w, h), "reject " + reason);
        check(Arrays.equals(left, a) && Arrays.equals(right, b), "unchanged " + reason);
        System.out.println("rejected " + reason);
    }

    private static int[] blur(int[] original, int w, int h) {
        int[] result = original.clone();
        for (int y = 2; y < h - 2; y++) {
            for (int x = 2; x < w - 2; x++) {
                int r = 0, g = 0, b = 0;
                for (int j = -2; j <= 2; j++) {
                    for (int k = -2; k <= 2; k++) {
                        int c = original[(y + j) * w + x + k];
                        r += (c >> 16) & 255;
                        g += (c >> 8) & 255;
                        b += c & 255;
                    }
                }
                result[y * w + x] = rgb(r / 25, g / 25, b / 25);
            }
        }
        return result;
    }

    public static void main(String[] args) {
        int w = 384, h = 256;
        noisyPair(w, h, 0, 0);
        noisyPair(383, 257, 5, -3);
        noisyPair(w, h, -7, 4);
        noisyPair(1920, 1080, 9, -6);

        int[] a = scene(w, h, 0, 0, 11, 0);
        int[] b = scene(w, h, 0, 0, 12, 0);
        for (int y = 83; y < 125; y++) {
            Arrays.fill(a, y * w + 66, y * w + 109, rgb(175, 15, 60));
            Arrays.fill(b, y * w + 121, y * w + 164, rgb(175, 15, 60));
        }
        int[] before = a.clone();
        check(BurstFusion.merge(a, b, w, h), "local motion");
        int changed = 0;
        for (int i = 0; i < a.length; i++) {
            if (a[i] == before[i]) continue;
            changed++;
            int x = i % w, y = i / w;
            if (y >= 83 && y < 125 && ((x >= 66 && x < 109) || (x >= 121 && x < 164)))
                throw new AssertionError("ghost");
        }
        check(changed > a.length / 2, "background merged");
        System.out.println("moving subject: 0 changed pixels in either footprint");

        a = scene(w, h, 0, 0, 0, 0);
        before = a.clone();
        check(BurstFusion.merge(a, scene(w, h, 3, -4, 0, 0), w, h), "clean alignment");
        check(Arrays.equals(before, a), "exact detail and borders");
        reject("large translation", a, scene(w, h, 25, -3, 0, 0), w, h);
        reject("exposure mismatch", a, scene(w, h, 0, 0, 0, 8), w, h);
        reject("blur", a, blur(a, w, h), w, h);
        b = scene(w, h, 0, 0, 0, 0);
        Arrays.fill(b, 0, b.length / 4, rgb(180, 150, 130));
        reject("large moving region", a, b, w, h);
        Random random = new Random(27);
        for (int i = 0; i < b.length; i++) b[i] = 0xff000000 | random.nextInt(1 << 24);
        reject("unrelated", a, b, w, h);
        Arrays.fill(a, rgb(47, 47, 47));
        reject("flat", a, a.clone(), w, h);
        for (int i = 0; i < a.length; i++) {
            a[i] = 0xff000000 | random.nextInt(17) * 0x010101;
            b[i] = 0xff000000 | random.nextInt(17) * 0x010101;
        }
        reject("flat + noise", a, b, w, h);
        for (int i = 0; i < a.length; i++) a[i] = (i % 8 < 4) ? 0xff666666 : 0xff222222;
        reject("periodic", a, a.clone(), w, h);
        reject("alias", a, a, w, h);
        reject("short input", a, new int[33], w, h);
        reject("overflow", a, b, Integer.MAX_VALUE, 3);
        check(!BurstFusion.merge(null, null, w, h), "null");
        if (args.length == 1 && args[0].equals("large")) noisyPair(4096, 3072, 13, -11);
        System.out.println("PASS checks=" + checks);
    }
}
