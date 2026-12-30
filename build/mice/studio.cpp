// Offline parametric mouse models and orthographic studio renderer. Units in mm.
// Original procedural geometry calibrated against EloShapes 3D Orthographic profiles and official photos.
// g++ -O3 -std=c++17 studio.cpp -lgdiplus -o studio.exe
// studio.exe model(0..4) width azimuth elevation output.png [zoom]
#include <windows.h>
#include <gdiplus.h>
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <string>
#include <vector>

using namespace std;

constexpr double pi = 3.141592653589793;

inline double sat(double x) { return clamp(x, 0., 1.); }
inline double mix_d(double a, double b, double f) { return a + (b - a) * sat(f); }
inline double curve(double x) {
    x = sat(x);
    return x * x * (3. - 2. * x);
}
inline double sq(double x) { return x * x; }
inline double gauss(double x) { return exp(-x * x); }
inline double power(double x, double e) { return copysign(pow(abs(x), e), x); }

struct V {
    double x = 0, y = 0, z = 0;
    V operator+(V b) const { return {x + b.x, y + b.y, z + b.z}; }
    V operator-(V b) const { return {x - b.x, y - b.y, z - b.z}; }
    V operator*(double b) const { return {x * b, y * b, z * b}; }
    V operator*(V b) const { return {x * b.x, y * b.y, z * b.z}; }
    double dot(V b) const { return x * b.x + y * b.y + z * b.z; }
    V cross(V b) const { return {y * b.z - z * b.y, z * b.x - x * b.z, x * b.y - y * b.x}; }
    double len() const { return sqrt(dot(*this)); }
    V norm() const { return *this * (1. / sqrt(max(1.e-18, dot(*this)))); }
};

constexpr V black{.012, .012, .014};

inline double rbox(double x, double y, double a, double b, double r) {
    x = abs(x) - a + r;
    y = abs(y) - b + r;
    return hypot(max(x, 0.), max(y, 0.)) + min(0., max(x, y)) - r;
}

inline double seg2d(double px, double py, double ax, double ay, double bx, double by) {
    double vx = bx - ax, vy = by - ay;
    double wx = px - ax, wy = py - ay;
    double t = sat((wx * vx + wy * vy) / max(1.e-12, vx * vx + vy * vy));
    return hypot(wx - vx * t, wy - vy * t);
}

// Smooth polynomial max (rounds 2D/3D CSG corners with radius k, C1 everywhere).
inline double smax(double a, double b, double k) {
    if (k <= 0.) return max(a, b);
    double h = max(k - abs(a - b), 0.) / k;
    return max(a, b) + h * h * k * 0.25;
}

// Monotone C1 cubic Hermite interpolation (Fritsch-Carlson) on N uniform knots in [0,1].
// Eliminates both pwl slope creases and Catmull-Rom overshoot.
template <size_t N>
double pchip(double t, const double (&y)[N]) {
    t = clamp(t, 0., .999999999) * (N - 1);
    int i = int(t);
    double u = t - i;
    auto slope_at = [&](int k) {
        if (k <= 0) return y[1] - y[0];
        if (k >= int(N) - 1) return y[N - 1] - y[N - 2];
        double d0 = y[k] - y[k - 1];
        double d1 = y[k + 1] - y[k];
        if (d0 * d1 <= 0.) return 0.;
        return 2. * d0 * d1 / (d0 + d1);
    };
    double m0 = slope_at(i);
    double m1 = slope_at(i + 1);
    double u2 = u * u, u3 = u2 * u;
    return (2. * u3 - 3. * u2 + 1.) * y[i]
         + (u3 - 2. * u2 + u) * m0
         + (-2. * u3 + 3. * u2) * y[i + 1]
         + (u3 - u2) * m1;
}

// Non-uniform monotone C1 cubic Hermite interpolation on N (xs, ys) knots.
template <size_t N>
double pchip_xy(double x, const double (&xs)[N], const double (&ys)[N]) {
    if (x <= xs[0]) return ys[0];
    if (x >= xs[N - 1]) return ys[N - 1];
    int i = 0;
    while (i + 1 < int(N) - 1 && x > xs[i + 1]) i++;
    auto sec = [&](int k) { return (ys[k + 1] - ys[k]) / max(1.e-9, xs[k + 1] - xs[k]); };
    auto slope = [&](int k) {
        if (k <= 0) return sec(0);
        if (k >= int(N) - 1) return sec(int(N) - 2);
        double d0 = sec(k - 1), d1 = sec(k);
        if (d0 * d1 <= 0.) return 0.;
        double w1 = 2. * (xs[k + 1] - xs[k]) + (xs[k] - xs[k - 1]);
        double w2 = (xs[k + 1] - xs[k]) + 2. * (xs[k] - xs[k - 1]);
        return (w1 + w2) / (w1 / d0 + w2 / d1);
    };
    double h = max(1.e-9, xs[i + 1] - xs[i]);
    double u = (x - xs[i]) / h;
    double u2 = u * u, u3 = u2 * u;
    return (2. * u3 - 3. * u2 + 1.) * ys[i]
         + (u3 - 2. * u2 + u) * h * slope(i)
         + (-2. * u3 + 3. * u2) * ys[i + 1]
         + (u3 - u2) * h * slope(i + 1);
}

// A curve sampled once and blurred, so its slope and curvature are continuous: kinks between
// knots otherwise show as ripples and patchy highlights. Ends are mirrored about their values,
// which keeps them exactly where they were.
struct Smooth {
    static constexpr int N = 2000;
    vector<double> y;
    template <typename F>
    Smooth(double sigma, F f) : y(N + 1) {
        vector<double> raw(N + 1);
        for (int i = 0; i <= N; i++) raw[i] = f(double(i) / N);
        int r = int(3. * sigma * N);
        for (int i = 0; i <= N; i++) {
            double sum = 0., total = 0.;
            for (int k = -r; k <= r; k++) {
                int j = i + k;
                double value = j < 0 ? 2. * raw[0] - raw[min(N, -j)]
                             : j > N ? 2. * raw[N] - raw[max(0, 2 * N - j)] : raw[j];
                double weight = gauss(k / (sigma * N * 1.4142));
                sum += value * weight;
                total += weight;
            }
            y[i] = sum / total;
        }
    }
    double operator()(double t) const {
        t = sat(t) * N;
        int i = min(N - 1, int(t));
        return y[i] + (y[i + 1] - y[i]) * (t - i);
    }
};

// Crisp minimalist vector SDF wordmark for LAMZU (u in [0, 5.2], v in [0, 1]).
double lamzuLogoDist(double u, double v) {
    double d = 99.;
    d = min(d, seg2d(u, v, 0.08, 0.05, 0.08, 0.95));
    d = min(d, seg2d(u, v, 0.08, 0.05, 0.72, 0.05));
    d = min(d, seg2d(u, v, 1.02, 0.05, 1.44, 0.95));
    d = min(d, seg2d(u, v, 1.86, 0.05, 1.44, 0.95));
    d = min(d, seg2d(u, v, 1.18, 0.38, 1.70, 0.38));
    d = min(d, seg2d(u, v, 2.14, 0.05, 2.14, 0.95));
    d = min(d, seg2d(u, v, 2.14, 0.95, 2.60, 0.35));
    d = min(d, seg2d(u, v, 3.06, 0.95, 2.60, 0.35));
    d = min(d, seg2d(u, v, 3.06, 0.05, 3.06, 0.95));
    d = min(d, seg2d(u, v, 3.34, 0.95, 4.08, 0.95));
    d = min(d, seg2d(u, v, 4.08, 0.95, 3.34, 0.05));
    d = min(d, seg2d(u, v, 3.34, 0.05, 4.08, 0.05));
    d = min(d, seg2d(u, v, 4.36, 0.95, 4.36, 0.25));
    d = min(d, seg2d(u, v, 5.08, 0.95, 5.08, 0.25));
    d = min(d, seg2d(u, v, 4.36, 0.25, 4.52, 0.05));
    d = min(d, seg2d(u, v, 4.52, 0.05, 4.92, 0.05));
    d = min(d, seg2d(u, v, 4.92, 0.05, 5.08, 0.25));
    return d;
}

// Endgame Gear's emblem, in mm: a bar over a hooked shape, slanted. Negative inside.
double eggLogoDist(double u, double v) {
    u -= .25 * v;
    auto box = [&](double x0, double x1, double y0, double y1) {
        return rbox(u - (x0 + x1) / 2, v - (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2, .12);
    };
    return min({box(0., 7., 3.45, 4.6), box(0., 1.9, 0., 2.95), box(0., 4.3, 1.85, 2.95),
                box(0., 7., 0., 1.15), box(5.1, 7., 0., 2.95)});
}

// Global model parameters.
int model;
bool maya, v2, atk, op, rgb;
double len_mm, wy, wz, wr, whw;
V eye, rightV, up, center;
int W, H;
double scale;

enum Mat { Shell, Rubber, Hub, HubRing, Thumb, Cable, Strain };

struct Hit {
    float z = -500;
    V p, n;
    Mat m;
};
vector<Hit> depth;

struct Vertex {
    V p, n, s;
};

inline V project(V p) {
    p = p - center;
    return {W * .5 + p.dot(rightV) * scale, H * .5 - p.dot(up) * scale, p.dot(eye)};
}

void triangle(Vertex a, Vertex b, Vertex c, Mat mat) {
    V e = b.s - a.s, f = c.s - a.s;
    double area = e.x * f.y - e.y * f.x;
    if (abs(area) < 1.e-10) return;
    int x1 = max(0, (int)ceil(min({a.s.x, b.s.x, c.s.x})));
    int x2 = min(W - 1, (int)floor(max({a.s.x, b.s.x, c.s.x})));
    int y1 = max(0, (int)ceil(min({a.s.y, b.s.y, c.s.y})));
    int y2 = min(H - 1, (int)floor(max({a.s.y, b.s.y, c.s.y})));
    double inv = 1. / area;
    for (int y = y1; y <= y2; y++) {
        for (int x = x1; x <= x2; x++) {
            double u = ((x - a.s.x) * f.y - (y - a.s.y) * f.x) * inv;
            double v = ((y - a.s.y) * e.x - (x - a.s.x) * e.y) * inv;
            if (u < -1.e-5 || v < -1.e-5 || u + v > 1.00001) continue;
            double z = a.s.z + u * e.z + v * f.z;
            auto& h = depth[y * W + x];
            if (z <= h.z) continue;
            double w0 = 1. - u - v;
            V n = (a.n * w0 + b.n * u + c.n * v).norm();
            h = {(float)z, a.p * w0 + b.p * u + c.p * v, n.dot(eye) < 0 ? n * (-1) : n, mat};
        }
    }
}

template <typename F>
void mesh(Mat m, int nu, int nv, F fun, bool wrap_u = false) {
    vector<Vertex> grid((nu + 1) * (nv + 1));
    vector<V> pos((nu + 1) * (nv + 1));
    for (int j = 0; j <= nv; j++) {
        double v = double(j) / nv;
        for (int i = 0; i <= nu; i++) {
            double u = (wrap_u && i == nu) ? 0. : double(i) / nu;
            pos[j * (nu + 1) + i] = fun(u, v);
        }
    }
    for (int j = 0; j <= nv; j++) {
        int jm = max(0, j - 1), jp = min(nv, j + 1);
        for (int i = 0; i <= nu; i++) {
            int im = wrap_u ? (i + nu - 1) % nu : max(0, i - 1);
            int ip = wrap_u ? (i + 1) % nu : min(nu, i + 1);
            V p = pos[j * (nu + 1) + i];
            V du = pos[j * (nu + 1) + ip] - pos[j * (nu + 1) + im];
            V dv = pos[jp * (nu + 1) + i] - pos[jm * (nu + 1) + i];
            V n = du.cross(dv);
            if (n.len() < 1.e-9) {
                n = V{0, j == 0 ? -1. : 1., 0};
            } else {
                n = n.norm();
            }
            grid[j * (nu + 1) + i] = {p, n, project(p)};
        }
    }
    if (wrap_u) {
        for (int j = 0; j <= nv; j++) {
            auto& a = grid[j * (nu + 1)];
            auto& b = grid[j * (nu + 1) + nu];
            b.p = a.p;
            b.s = a.s;
            V avg = (a.n + b.n).norm();
            a.n = avg;
            b.n = avg;
        }
    }
    for (int j = 0; j < nv; j++) {
        for (int i = 0; i < nu; i++) {
            auto& a = grid[j * (nu + 1) + i];
            auto& b = grid[j * (nu + 1) + i + 1];
            auto& c = grid[(j + 1) * (nu + 1) + i + 1];
            auto& d = grid[(j + 1) * (nu + 1) + i];
            triangle(a, b, c, m);
            triangle(a, c, d, m);
        }
    }
}

// -----------------------------------------------------------------------------
// EloShapes 3D Orthographic calibrated curves (t = 0 nose -> 1 rear).
// -----------------------------------------------------------------------------

double halfWidthKnots(double t) {
    t = sat(t);
    if (maya) {
        // EloShapes Top right-half (pure shell, 124.4 x 64.9 mm), calibrated to W/L = 0.5214.
        static const double xs[] = {0.0, 0.01, 0.02, 0.03, 0.05, 0.08, 0.12, 0.16, 0.22, 0.30,
                                    0.40, 0.50, 0.60, 0.68, 0.74, 0.80, 0.86, 0.91, 0.95, 0.975, 0.99, 1.0};
        static const double ys[] = {0.0, 9.5, 12.9, 16.2, 22.15, 27.2, 30.25, 31.30, 31.60, 31.55,
                                    31.25, 31.25, 31.65, 32.65, 32.80, 31.30, 27.95, 23.85, 18.45, 13.35, 9.25, 0.0};
        if (t < 0.01) return ys[1] * sqrt(t / 0.01);
        if (t > 0.99) return ys[20] * sqrt((1. - t) / 0.01);
        return pchip_xy(t, xs, ys);
    }
    if (atk) {
        // EloShapes Top right-half (pure shell, 120.6 x 64.0 mm), calibrated to W/L = 0.5317.
        static const double xs[] = {0.0, 0.01, 0.02, 0.03, 0.05, 0.08, 0.12, 0.16, 0.22, 0.30,
                                    0.40, 0.50, 0.60, 0.68, 0.74, 0.80, 0.86, 0.91, 0.95, 0.975, 0.99, 1.0};
        static const double ys[] = {0.0, 13.35, 16.8, 20.1, 24.15, 27.2, 29.55, 30.20, 30.20, 30.20,
                                    30.20, 30.55, 31.55, 32.22, 32.22, 30.88, 28.20, 24.18, 18.85, 14.08, 9.75, 0.0};
        if (t < 0.01) return ys[1] * sqrt(t / 0.01);
        if (t > 0.99) return ys[20] * sqrt((1. - t) / 0.01);
        return pchip_xy(t, xs, ys);
    }
    // OP1 8K / RGB (118.2 x 60.5 mm), calibrated to W/L = 0.5140.
    static const double xs[] = {0.0, 0.01, 0.02, 0.03, 0.05, 0.08, 0.12, 0.16, 0.22, 0.30,
                                0.40, 0.50, 0.60, 0.68, 0.74, 0.80, 0.86, 0.91, 0.95, 0.975, 0.99, 1.0};
    static const double ys[] = {0.0, 13.3, 16.35, 19.35, 23.02, 25.42, 27.72, 27.72, 27.72, 27.72,
                                27.42, 27.72, 29.08, 30.08, 30.42, 29.42, 27.42, 24.10, 19.38, 14.42, 10.0, 0.0};
    if (t < 0.01) return ys[1] * sqrt(t / 0.01);
    if (t > 0.99) return ys[20] * sqrt((1. - t) / 0.01);
    return pchip_xy(t, xs, ys);
}

// Blurred along the angle that rounds the two ends, where the width leaves 0 in a straight line.
double halfWidth(double t) {
    static const Smooth smooth(.028, [](double v) { return halfWidthKnots(.5 - .5 * cos(v * pi)); });
    return max(0., smooth(acos(clamp(1. - 2. * t, -1., 1.)) / pi));
}

// Pure shell dorsal height (mm), calibrated to EloShapes Right view (total height with skates, wheel excluded).
double topHeightKnots(double t) {
    t = sat(t);
    if (maya) {
        // Peak 40.02 mm at t=0.52; wheel excluded smoothly across t=0.11..0.27; rear curve exact through t=1.0!
        static const double ys[] = {12.3, 17.7, 21.0, 24.4, 27.8, 31.0, 34.35, 36.35, 38.35, 39.35, 40.02,
                                    40.02, 39.35, 38.35, 36.69, 34.69, 31.35, 27.68, 22.68, 15.8, 7.67};
        return pchip(t, ys);
    }
    if (atk) {
        // Peak 38.65 mm at t=0.58; HIGH visor beak nose 16.32 mm; wheel excluded across t=0.13..0.29.
        static const double ys[] = {16.32, 19.0, 21.65, 24.1, 26.5, 28.7, 31.65, 33.65, 35.31, 36.65, 37.98,
                                    38.65, 38.65, 38.31, 36.98, 35.31, 32.32, 28.65, 23.65, 16.99, 7.33};
        return pchip(t, ys);
    }
    // OP1 8K / RGB: peak 37.96 mm at t=0.60; sleek wedge nose 13.6 mm; wheel excluded across t=0.13..0.27.
    static const double ys[] = {13.6, 17.6, 20.5, 22.9, 25.2, 27.5, 30.5, 32.4, 34.0, 35.63, 36.63,
                                37.62, 37.96, 37.62, 36.63, 34.70, 32.10, 28.20, 23.30, 17.30, 9.50};
    return pchip(t, ys);
}

double topHeight(double t) {
    static const Smooth smooth(.035, topHeightKnots);
    return smooth(t);
}

// Lower edge height z_bot(t): flat base at 0.0 mm. Front chin and rear heel profiles are sculpted
// solely by frontNoseInset / rearHeelInset below to avoid double-cutting the underside bevels.
double botHeight(double t) {
    t = sat(t);
    double front = 0., rear = 0.;
    if (maya) {
        if (t < 0.012) front = 2.4 * sq(1. - t / 0.012);
        if (t > 0.985) rear = 1.8 * sq((t - 0.985) / 0.015);
    } else if (atk) {
        if (t < 0.012) front = 2.6 * sq(1. - t / 0.012);
        if (t > 0.985) rear = 1.8 * sq((t - 0.985) / 0.015);
    } else {
        if (t < 0.012) front = 2.4 * sq(1. - t / 0.012);
        if (t > 0.985) rear = 2.0 * sq((t - 0.985) / 0.015);
    }
    return max(front, rear);
}

// Smooth cross-section half-width fraction as a function of polar angle a in [0, pi] (0=top crest, pi=bottom center).
// Parameterizing cw = sin(a) * mult(a) on the rounded dome gives a silky horizontal-tangent crest (zero V-ridge!)
// and exact EloShapes Back silhouette width everywhere down the flanks.
double crossWidthKnots(double a) {
    a = clamp(a, 0., pi);
    double hf = 0.5 + 0.5 * cos(a);
    double base_x;
    if (maya) {
        // Upper dome mult(a) calibrated directly to EloShapes Back envelope across all t.
        static const double angs[] = {0.0, 0.196, 0.393, 0.589, 0.785, 0.982, 1.178, 1.374, 1.571,
                                      1.767, 1.963, 2.160, 2.356, 2.553, 2.749, 2.945, pi};
        static const double cws[]  = {0.0, 0.242, 0.392, 0.570, 0.714, 0.836, 0.910, 0.966, 0.968,
                                      0.958, 0.968, 0.978, 0.988, 0.988, 0.958, 0.906, 0.0};
        if (a < 0.70) {
            static const double ra[] = {0.0, 0.196, 0.393, 0.589, 0.785};
            static const double rv[] = {1.12, 1.10, 1.045, 1.026, 1.010};
            double blend = curve((0.70 - a) / 0.20);
            double dome = sin(a) * pchip_xy(a, ra, rv);
            double body = pchip_xy(a, angs, cws);
            base_x = body * (1. - blend) + dome * blend;
        } else {
            base_x = pchip_xy(a, angs, cws);
        }
    } else if (atk) {
        static const double angs[] = {0.0, 0.196, 0.393, 0.589, 0.785, 0.982, 1.178, 1.374, 1.571,
                                      1.767, 1.963, 2.160, 2.356, 2.553, 2.749, 2.945, pi};
        static const double cws[]  = {0.0, 0.214, 0.356, 0.538, 0.684, 0.808, 0.892, 0.946, 0.962,
                                      0.968, 0.978, 0.996, 0.996, 0.970, 0.938, 0.900, 0.0};
        if (a < 0.70) {
            static const double ra[] = {0.0, 0.196, 0.393, 0.589, 0.785};
            static const double rv[] = {1.05, 1.01, 0.965, 0.968, 0.968};
            double blend = curve((0.70 - a) / 0.20);
            double dome = sin(a) * pchip_xy(a, ra, rv);
            double body = pchip_xy(a, angs, cws);
            base_x = body * (1. - blend) + dome * blend;
        } else {
            base_x = pchip_xy(a, angs, cws);
        }
    } else {
        static const double angs[] = {0.0, 0.196, 0.393, 0.589, 0.785, 0.982, 1.178, 1.374, 1.571,
                                      1.767, 1.963, 2.160, 2.356, 2.553, 2.749, 2.945, pi};
        static const double cws[]  = {0.0, 0.188, 0.356, 0.536, 0.700, 0.830, 0.890, 0.934, 0.942,
                                      0.968, 0.978, 0.992, 0.996, 0.980, 0.954, 0.894, 0.0};
        if (a < 0.70) {
            static const double ra[] = {0.0, 0.196, 0.393, 0.589, 0.785};
            static const double rv[] = {0.98, 0.965, 0.940, 0.966, 0.990};
            double blend = curve((0.70 - a) / 0.20);
            double dome = sin(a) * pchip_xy(a, ra, rv);
            double body = pchip_xy(a, angs, cws);
            base_x = body * (1. - blend) + dome * blend;
        } else {
            base_x = pchip_xy(a, angs, cws);
        }
    }
    // Keep exact flat bottom plate crisp without sharp edge pinching near a=pi.
    if (hf < 0.008) base_x *= sqrt(max(0., hf / 0.008));
    return base_x;
}

double crossWidthAtAngle(double a) {
    static const Smooth smooth(.05, [](double u) { return crossWidthKnots(u * pi); });
    // The flat base ends in a square corner, which stays sharp.
    double u = sat(a / pi), keep = curve((u - .86) / .08);
    return smooth(u) * (1. - keep) + crossWidthKnots(a) * keep;
}

double crossWidthFrac(double hf) {
    hf = sat(hf);
    return crossWidthAtAngle(acos(clamp(2. * hf - 1., -1., 1.)));
}

// Smooth front & rear underside tuck profiles matched directly to EloShapes Right nose/rear curves (single source of truth).
double frontNoseInset(double z, double t) {
    if (t >= 0.08) return 0.;
    double fade_t = curve((0.08 - t) / 0.08);
    if (maya) {
        // EloShapes Right (nose->back): z=0.5:3.7, z=2.5:3.3, z=4.5:2.7, z=7.0:1.2, z=9.0:0.0.
        static const double zs[] = {0.0, 2.0, 4.5, 7.0, 9.2};
        static const double ds[] = {3.9, 3.5, 2.6, 1.2, 0.0};
        return fade_t * pchip_xy(z, zs, ds);
    }
    if (atk) {
        // EloShapes Right: sharp angled chin under high visor beak (z=0.5:5.0 -> z=14.2:0.0).
        static const double zs[] = {0.0, 2.0, 5.0, 8.5, 11.8, 14.5};
        static const double ds[] = {5.3, 4.4, 3.0, 1.5, 0.55, 0.0};
        return fade_t * pchip_xy(z, zs, ds);
    }
    // OP1: clean slanted nose chin (z=0.5:4.7 -> z=11.8:0.0).
    static const double zs[] = {0.0, 2.0, 4.5, 7.5, 10.0, 12.0};
    static const double ds[] = {5.0, 4.0, 2.6, 1.25, 0.45, 0.0};
    return fade_t * pchip_xy(z, zs, ds);
}

double rearHeelInset(double z, double t) {
    if (t <= 0.78) return 0.;
    double fade_t = curve((t - 0.78) / 0.22);
    if (maya) {
        static const double zs[] = {0.0, 2.0, 4.2, 6.5, 8.6};
        static const double ds[] = {5.4, 4.0, 2.2, 0.65, 0.0};
        return fade_t * pchip_xy(z, zs, ds);
    }
    if (atk) {
        static const double zs[] = {0.0, 2.0, 4.0, 6.0, 7.8};
        static const double ds[] = {4.8, 3.5, 1.8, 0.45, 0.0};
        return fade_t * pchip_xy(z, zs, ds);
    }
    static const double zs[] = {0.0, 2.0, 4.4, 6.8, 9.0};
    static const double ds[] = {5.8, 4.3, 2.4, 0.8, 0.0};
    return fade_t * pchip_xy(z, zs, ds);
}

// Unified 3D closed signed distance to the LMB/RMB trigger paddle perimeter.
// Negative = on the trigger blade, 0 = the single continuous seam/overhang lip, positive = main body shell.
// Using ONE closed SDF for both shellCore() relief and shade() ink guarantees every top, side, front,
// and center line meets seamlessly at every corner from every angle.
double triggerLipZ(double x, double y) {
    double X = abs(x);
    if (maya) {
        // EloShapes Front/Left + ref8/ref12: low horizontal lip (~10.6 mm) rising gently back along the flank.
        return 10.6 + 0.145 * max(0., y - 3.0) + 0.85 * sq(sat((X - 18.0) / 12.0));
    }
    if (atk) {
        // EloShapes Front/Left + ref9: HIGH visor beak lip (~14.5 mm) rising subtly toward the cheeks & rear.
        return 14.5 + 0.115 * max(0., y - 2.0) + 1.10 * sq(sat((X - 16.0) / 14.0));
    }
    // OP1 8K / RGB (Front/Left + ref7): gentle flat-bottomed lip (~11.3 mm) sweeping up into straight guide walls.
    return 11.3 + 0.110 * max(0., y - 2.0) + 0.90 * sq(sat((X - 13.0) / 12.0));
}

// Returns signed distance to the nearest trigger paddle (LMB or RMB) on the upper shell.
// Also sets *on_front_lip to [0..1] indicating proximity to the lower overhanging front lip.
double triggerPaddleSDF(double x, double y, double z, double w, double* on_front_lip = nullptr) {
    double X = abs(x);
    double z_lip = triggerLipZ(x, y);
    double d_lip = z_lip - z;

    if (maya) {
        double y_stop = 57.5 - 4.4 * sq(x / 30.0);
        double d_rear = y - y_stop;
        // Center split stays tightly along x=0 behind the wheel, wrapping wide around the nose wheel channel (|x|=4.8).
        double inner_x = (y < wy + 8.5) ? 4.85 : 0.0;
        double d_inner = inner_x - X;
        // Side rail sits just inside the flank contour along the main blade and merges cleanly into the front lip.
        double side_limit = w - 1.95;
        double d_side = X - side_limit;
        // Behind the front nose, suppress d_side smoothly when dropping down onto the front nose face so the
        // front lip alone closes the nose edge smoothly without pinching in at t -> 0.
        double nose_open = curve((y - 7.5) / 6.5);
        double d_outer = mix_d(d_lip, smax(d_side, d_lip, 2.2), nose_open);
        double d_front_inner = smax(d_inner, d_lip, (y < wy + 8.5) ? 1.6 : 0.4);
        double d = smax(smax(d_rear, d_front_inner, 0.8), d_outer, 1.8);
        if (on_front_lip) {
            double lip_w = curve((0.9 - abs(d_lip - d)) / 0.8) * curve((22.0 - y) / 6.0);
            *on_front_lip = lip_w;
        }
        return d;
    }
    if (atk) {
        double y_stop = 50.5;
        double d_rear = y - y_stop;
        // Flat center spine strip runs from wheel pocket straight to the front visor lip (|x| = 4.40).
        double inner_x = (y < wy + 8.6) ? 4.40 : 0.0;
        double d_inner = inner_x - X;
        // Outer seam tracks the flank edge cleanly, merging into the visor lip across the nose curve.
        double side_limit = w - 1.65;
        double d_side = X - side_limit;
        double nose_open = curve((y - 7.0) / 5.5);
        double d_outer = mix_d(d_lip, smax(d_side, d_lip, 2.0), nose_open);
        double d_front_inner = smax(d_inner, d_lip, (y < wy + 8.6) ? 1.0 : 0.4);
        double d = smax(smax(d_rear, d_front_inner, 0.7), d_outer, 1.5);
        if (on_front_lip) {
            double lip_w = curve((0.9 - abs(d_lip - d)) / 0.8) * curve((20.0 - y) / 5.5);
            *on_front_lip = lip_w;
        }
        return d;
    }
    // Endgame Gear OP1 8K / RGB:
    // Closed rounded paddle framed inside continuous straight outer side-guide walls (|x| = 24.4 mm).
    // Inner split runs straight down x=0 (wrapping wheel well) and closes seamlessly at the front lip z_lip
    // (ZERO center line continuing down to the oval cable-exit pocket!).
    double y_stop = 47.8;
    double d_rear = y - y_stop;
    double d_inner = -X;
    double side_limit = 24.4;
    double d_side = X - side_limit;
    double d_outer = smax(d_side, d_lip, 3.2);
    double d_front_inner = smax(d_inner, d_lip, 1.2);
    double d = smax(smax(d_rear, d_front_inner, 1.0), d_outer, 1.6);
    if (on_front_lip) {
        double lip_w = curve((0.9 - abs(d_lip - d)) / 0.8) * curve((16.0 - y) / 5.0);
        *on_front_lip = lip_w;
    }
    return d;
}

// Compute actual shell surface relief for wheel well, unified trigger seam/overhang, and center channels.
double topRelief(double x, double y, double z, double w) {
    double X = abs(x);
    double drop = 0.;

    double slot_hw = maya ? 4.75 : atk ? 4.40 : 4.15;
    double slot_hl = maya ? 9.6 : atk ? 9.9 : 9.2;
    double slot_d = rbox(x, y - wy, slot_hw, slot_hl, 2.2);
    if (slot_d < 1.0) {
        drop += (maya ? 8.2 : 7.8) * curve((1.0 - slot_d) / 1.45);
    }

    if (maya && y < wy + 0.5) {
        double ch = curve((5.10 - X) / 1.25) * curve((wy + 0.5 - y) / 4.8);
        drop += 2.25 * ch;
    } else if (atk && y < wy - 8.2 && X < 4.35) {
        drop += 0.28 * curve((wy - 8.2 - y) / 2.0);
    }
    if (maya) {
        double finger_c = curve((X - 6.0) / 4.5) * curve((w - 6.0 - X) / 4.5);
        drop += 0.30 * finger_c * curve((44. - y) / 18.) * curve((y - 2.) / 4.);
    } else if (atk) {
        double finger_c = gauss((X - 15.0) / 6.5);
        drop += 0.32 * finger_c * curve((46. - y) / 16.) * curve((y - 2.) / 5.);
    }

    // Carve the ONE closed trigger paddle seam groove cleanly into the shell surface.
    if (y < 60.0 && z > triggerLipZ(x, y) - 2.0) {
        double lip_w = 0.;
        double pd = triggerPaddleSDF(x, y, z, w, &lip_w);
        double seam = abs(pd);
        if (seam < 1.4) {
            double groove_d = (maya ? 0.62 : atk ? 0.68 : 0.64) + 0.22 * lip_w;
            drop += groove_d * gauss(seam / 0.44);
        }
    }
    return drop;
}

// Smooth cross-section point from (u, v) using exact monotone C1 EloShapes curves.
V shellCore(double u, double v) {
    double t = 0.5 - 0.5 * cos(v * pi);
    double th = (u - 0.5) * 2. * pi;
    double a = abs(th);
    double side_sign = (th >= 0. ? 1. : -1.);
    if (u == 0. || abs(u - 0.5) < 1.e-9) side_sign = 0.;

    double y = t * len_mm;
    double w = halfWidth(t);
    double h = topHeight(t);
    double zb = botHeight(t);
    double span_z = max(0.05, h - zb);

    double hf = 0.5 + 0.5 * cos(a);
    double z = zb + hf * span_z;

    double cw = crossWidthAtAngle(a);
    double x_mag = cw * w;
    // Slight inward waist concavity along middle flank on Maya X only (EloShapes: Inward vs Flat).
    if (maya) {
        double grip = gauss((t - 0.42) / 0.17) * gauss((hf - 0.35) / 0.25);
        x_mag -= 0.40 * grip * sin(a);
    }
    double xx = side_sign * x_mag;

    // Exact EloShapes nose overhang & rear heel bevel tuck!
    y += frontNoseInset(z, t);
    y -= rearHeelInset(z, t);

    // Carve real 3D trigger undercut step directly from the SAME closed triggerPaddleSDF as the seam ink!
    if (y < 24.0 && z > triggerLipZ(xx, y) - 2.2) {
        double lip_w = 0.;
        double pd = triggerPaddleSDF(xx, y, z, w, &lip_w);
        if (lip_w > 0.01 && abs(pd) < 1.2) {
            double front_w = curve((11.5 - y) / 8.0);
            double band = curve((0.95 - abs(pd)) / 0.45);
            y += (maya ? 1.40 : atk ? 2.25 : 1.15) * band * lip_w * front_w;
        }
    }

    // Carve real 3D relief into the upper surface (wheel well, trigger seams, grooves).
    if (hf > 0.50 && z > h * 0.30) {
        double relief = topRelief(xx, y, z, w);
        z -= relief * curve((hf - 0.50) / 0.22);
    }

    return {xx, y, z};
}

double leftFlankX(double y, double z) {
    double t = sat(y / len_mm);
    double w = halfWidth(t);
    double h = topHeight(t);
    double zb = botHeight(t);
    double hf = sat((z - zb) / max(0.05, h - zb));
    double a = acos(clamp(2. * hf - 1., -1., 1.));
    double x_mag = crossWidthAtAngle(a) * w;
    if (maya) {
        double grip = gauss((t - 0.42) / 0.17) * gauss((hf - 0.35) / 0.25);
        x_mag -= 0.40 * grip * sin(a);
    }
    return -x_mag;
}

struct SideButtonSpec {
    double y0, y1;
    double z0, z1;
    double slope;
    double corner_r;
    double out;
    double bevel;
};

SideButtonSpec sideButtonSpec(int k) {
    if (maya) {
        if (k == 0) return {36.8, 51.8, 21.0, 25.4, 0.160, 1.55, 1.55, 0.58};
        return {54.0, 68.8, 23.2, 27.5, 0.055, 1.55, 1.55, 0.58};
    }
    if (atk) {
        if (k == 0) return {37.2, 51.8, 19.8, 23.6, 0.135, 0.90, 1.48, 0.48};
        return {53.4, 67.6, 21.5, 25.2, 0.050, 0.90, 1.48, 0.48};
    }
    if (k == 0) return {34.8, 49.6, 19.2, 22.9, 0.125, 0.80, 1.35, 0.45};
    return {51.0, 65.4, 20.9, 24.6, 0.045, 0.80, 1.35, 0.45};
}

double sideButtonSocket(double y, double z) {
    double best = 0.;
    for (int k = 0; k < 2; k++) {
        SideButtonSpec sb = sideButtonSpec(k);
        double cy = 0.5 * (sb.y0 + sb.y1);
        double hy = 0.5 * (sb.y1 - sb.y0) + 0.30;
        double cz = 0.5 * (sb.z0 + sb.z1) + (y - cy) * sb.slope;
        double hz = 0.5 * (sb.z1 - sb.z0) + 0.30;
        double d = rbox(y - cy, z - cz, hy, hz, sb.corner_r + 0.25);
        if (d < 0.25) best = max(best, 0.62 * curve((0.25 - d) / 0.38));
    }
    return best;
}

V shell(double u, double v) {
    V p = shellCore(u, v);
    if (p.x < -12.0 && p.y > 28.0 && p.y < 76.0) {
        double recess = sideButtonSocket(p.y, p.z);
        if (recess > 0.) p.x += recess;
    }
    return p;
}

void addSideButton(int k) {
    SideButtonSpec sb = sideButtonSpec(k);
    double cy = 0.5 * (sb.y0 + sb.y1);
    double hy = 0.5 * (sb.y1 - sb.y0);
    double cz0 = 0.5 * (sb.z0 + sb.z1);
    double hz = 0.5 * (sb.z1 - sb.z0);

    const int nu = 72, nv = 22;
    mesh(Thumb, nu, nv, [=](double u, double v) {
        double ang = u * 2. * pi;
        double dy = cos(ang), dz = sin(ang);
        double lo = 0., hi = max(hy, hz) * 1.5;
        for (int it = 0; it < 18; it++) {
            double mid = 0.5 * (lo + hi);
            if (rbox(dy * mid, dz * mid, hy, hz, sb.corner_r) < 0.) lo = mid;
            else hi = mid;
        }
        double scale_r = lo;
        double frac, depth_off;
        if (v < 0.68) {
            frac = v / 0.68 * 0.85;
            depth_off = sb.out;
        } else if (v < 0.86) {
            double bt = (v - 0.68) / 0.18;
            frac = 0.85 + 0.15 * sin(bt * pi * 0.5);
            depth_off = sb.out - sb.bevel * (1. - cos(bt * pi * 0.5));
        } else {
            double st = (v - 0.86) / 0.14;
            frac = 1.0;
            depth_off = (sb.out - sb.bevel) * (1. - st) - 1.20 * st;
        }
        double ly = dy * scale_r * frac;
        double lz = dz * scale_r * frac;
        double y = cy + ly;
        double z = cz0 + ly * sb.slope + lz;
        double sx = leftFlankX(y, z);
        double eps = 0.4;
        double nx_y = -(leftFlankX(y + eps, z) - leftFlankX(y - eps, z)) / (2. * eps);
        double nx_z = -(leftFlankX(y, z + eps) - leftFlankX(y, z - eps)) / (2. * eps);
        V out_n = V{-1., -nx_y, -nx_z}.norm();
        double dome = (v < 0.68) ? 0.15 * (1. - sq(frac / 0.85)) : 0.;
        return V{sx, y, z} + out_n * (depth_off + dome);
    }, true);
}

void modelMouse() {
    mesh(Shell, 240, 272, shell, true);

    double wheel_y = wy;
    double inner_r = atk ? 7.35 : maya ? 7.20 : 6.75;
    double rim_r = atk ? 9.50 : maya ? 8.85 : 8.40;
    double hub_hw = atk ? 3.56 : maya ? 4.10 : 3.45;

    mesh(Rubber, 48, 320, [=](double u, double v) {
        double a = (u - 0.5) * pi;
        double phi = v * 2. * pi;
        double xn = sin(a);
        double crown = wr - (maya ? 0.82 : 0.40) * pow(abs(xn), 2.4);
        double r = crown;
        if (maya) {
            double pos = phi * wr - 1.15 * sin(xn * 3.1);
            double g = abs(remainder(pos, 3.05));
            r -= 0.34 * gauss(g / 0.24) + 0.14 * gauss((abs(xn) - 0.90) / 0.045);
        } else if (atk) {
            double wave = cos(phi * 52.);
            double land = curve((wave + 0.18) / 0.36);
            r -= 0.24 * (1. - land);
            if (abs(xn) > 0.88) r -= 0.34 * curve((abs(xn) - 0.88) / 0.12);
        } else {
            double wave = cos(phi * 40.);
            double land = curve((wave + 0.20) / 0.40);
            r -= 0.28 * (1. - land);
        }
        return V{xn * whw, wheel_y + r * sin(phi), wz + r * cos(phi)};
    }, true);

    if (atk) {
        for (int side = -1; side <= 1; side += 2) {
            mesh(HubRing, 18, 120, [=](double u, double v) {
                double phi = v * 2. * pi;
                double rad = inner_r + (rim_r - inner_r) * u;
                double x = side * (hub_hw + 0.13 * sin(u * pi));
                return V{x, wheel_y + rad * sin(phi), wz + rad * cos(phi)};
            }, true);
        }
    }
    mesh(Hub, 20, 96, [=](double u, double v) {
        double phi = v * 2. * pi;
        double b = u * pi;
        double core_r = atk ? inner_r + 0.15 : maya ? wr - 0.80 : wr - 0.55;  // meets the tyre: no gap
        return V{(hub_hw - (atk ? 0.18 : 0.05)) * power(cos(b), 0.22),
                 wheel_y + core_r * power(sin(b), 0.22) * sin(phi),
                 wz + core_r * power(sin(b), 0.22) * cos(phi)};
    }, true);

    addSideButton(0);
    addSideButton(1);

    if (op) {
        mesh(Strain, 32, 88, [](double u, double v) {
            double a = u * 2. * pi;
            double s = v * 13.5 - 1.5;
            double rad_base = 2.40 - 0.32 * curve(v);
            double notch = 0.;
            for (double ns : {3.2, 6.1, 9.0}) notch = max(notch, gauss((s - ns) / 0.50));
            double side_mask = sat(abs(cos(a)) * 1.4 - 0.15);
            double r = rad_base * (1. - 0.28 * notch * side_mask);
            double cx = power(cos(a), 0.65), cz = power(sin(a), 0.65);
            double yc = -s;
            double zc = 5.4 + 0.20 * max(0., s);
            return V{r * cx, yc, zc + r * cz};
        }, true);

        mesh(Cable, 24, 88, [](double u, double v) {
            double a = u * 2. * pi;
            double s = 11.4 + 17.5 * v;
            double bend = max(0., s - 12.2);
            double r = 1.52 + 0.03 * cos(s * 14. + 8. * a);
            double cx = 0.016 * bend * bend;
            double zc = 5.4 + 0.20 * 11.4 + 0.11 * bend - 0.008 * bend * bend;
            return V{cx + r * cos(a), -s, zc + r * sin(a)};
        }, true);
    }
}

V shade(Hit h, int ix, int iy) {
    double x = h.p.x, y = h.p.y, z = h.p.z, X = abs(x), t = y / len_mm;
    V n = h.n, base = black, glow{};
    double spec = 0.045, roughness = 11.0, ao = 1.0;

    if (h.m == Shell) {
        if (rgb)       base = V{0.036, 0.041, 0.048};
        else if (atk)  { base = V{0.026, 0.027, 0.032}; spec = 0.056; }
        else if (v2)   base = V{0.53, 0.36, 0.78};
        else if (maya) base = V{0.80, 0.81, 0.83};
        else           base = V{0.78, 0.79, 0.81};

        double height = topHeight(t), w = halfWidth(t);

        double slot_hw = maya ? 4.75 : atk ? 4.40 : 4.15;
        double slot_hl = maya ? 9.6 : atk ? 9.9 : 9.2;
        double slot_d = rbox(x, y - wy, slot_hw, slot_hl, 2.2);
        if (z > height * 0.45 && slot_d < 0.0) {
            base = V{0.007, 0.007, 0.009};
            spec = 0.01;
            ao *= 0.24;
        } else if (z > height * 0.45 && slot_d < 1.5) {
            ao *= 0.54 + 0.46 * curve(slot_d / 1.5);
        }

        // Single closed trigger paddle seam & overhang shadow (guaranteed continuous across top, side, front, and center).
        if (y < 60.0 && z > triggerLipZ(x, y) - 2.0) {
            double lip_w = 0.;
            double pd = triggerPaddleSDF(x, y, z, w, &lip_w);
            double seam = abs(pd);
            double half_w = 0.34 + (maya ? 0.14 : atk ? 0.22 : 0.12) * lip_w;
            if (seam < half_w + 0.9) {
                double ink = curve((half_w - seam) / 0.16);
                V ink_col = atk ? V{0.004, 0.004, 0.006} : V{0.012, 0.012, 0.016};
                base = base * (1. - ink) + ink_col * ink;
                spec = spec * (1. - ink) + 0.008 * ink;
                ao *= 1. - (atk ? 0.62 : 0.44) * gauss(seam / (0.50 + 0.24 * lip_w));
            }
        }
        // Subtle nose center bridge & ATK glossy spine strip (clipped strictly at triggerLipZ so nothing leaks below!).
        if (maya && y < wy - 8.5 && X < 5.5 && z >= triggerLipZ(x, y)) {
            double ch = curve((5.2 - X) / 1.5) * curve((wy - 8.0 - y) / 3.0);
            base = base * (1. - 0.06 * ch);
        } else if (atk && y < wy - 8.2 && X < 4.25 && z >= triggerLipZ(x, y) - 0.4) {
            base = V{0.016, 0.017, 0.020};
            spec = 0.095;
            roughness = 18.;
            double led = rbox(x, y - 10.5, 1.55, 0.42, 0.40);
            if (led < 0.) {
                base = V{0.44, 0.52, 0.65};
                glow = V{0.20, 0.27, 0.36};
            } else if (led < 0.35) {
                ao *= 0.45;
            }
        }

        // Crisp thin bottom base-plate rim (per ref7/ref8/ref9).
        if (z < 0.85) {
            base = (op && !rgb) ? V{0.032, 0.033, 0.038} : V{0.018, 0.019, 0.022};
            spec = 0.025;
        }
        // Front USB-C recess matched to EloShapes Front Combo positions.
        if (!op && y < 7.5) {
            double ud = rbox(x, z - (maya ? 5.0 : 5.6), maya ? 4.2 : 4.4, maya ? 1.8 : 2.0, 1.4);
            if (ud < 0.) {
                base = V{0.005, 0.005, 0.007};
                spec = 0.006;
            } else if (atk && ud < 0.55) {
                base = base * 0.45 + V{0.075, 0.078, 0.088} * 0.55;
            }
        }
        // OP1 front oval cable exit pocket (matches EloShapes Front Combo when cable hidden).
        if (op && y < 6.0 && rbox(x, z - 5.4, 4.3, 1.9, 1.6) < 0.) {
            base = V{0.014, 0.015, 0.018};
            spec = 0.010;
        }

        // Maya X / V2 crisp SDF LAMZU side wordmark + cyan indicator slit.
        if (maya && x < 0 && y > 15.0 && y < 34.0 && z > 4.2 && z < 13.0) {
            if (rbox(y - 23.8, z - 5.8, 3.6, 0.42, 0.38) < 0.) {
                return V{0.16, 0.80, 0.98};
            }
            double u_logo = (y - 17.5) / 2.65;
            double v_logo = (z - 7.8) / 3.0;
            if (u_logo >= -0.1 && u_logo <= 5.25 && v_logo >= -0.1 && v_logo <= 1.1) {
                double ld = lamzuLogoDist(u_logo, v_logo);
                double ink = curve((0.12 - ld) / 0.06);
                if (ink > 0.) {
                    V gold = v2 ? V{0.92, 0.84, 0.99} : V{0.68, 0.45, 0.14};
                    base = base * (1. - ink) + gold * ink;
                }
            }
        }

        // Endgame Gear OP1 8K crisp geometric emblem on front-left flank.
        if (op && !rgb && x < 0 && y > 11.0 && y < 24.0 && z > 5.0 && z < 12.5) {
            double ink = curve((.10 - eggLogoDist(y - 12.8, z - 6.3)) / .20);
            base = base * (1. - ink) + V{0.03, 0.03, 0.035} * ink;
        }

        if (x < -12.0 && y > 30.0 && y < 74.0) {
            ao *= 1. - 0.45 * sideButtonSocket(y, z);
        }

        if (rgb) {
            double tri = min({abs(remainder(x, 11.2)),
                              abs(remainder(x * 0.5 + y * 0.866, 11.2)),
                              abs(remainder(x * 0.5 - y * 0.866, 11.2))});
            double ribs = gauss(tri / 0.52);
            double rear_d = hypot(x * 0.96, (y - 86.0) * 0.82);
            double core = 2.0 * gauss(rear_d / 14.5) + 0.55 * gauss(rear_d / 25.0);
            double mid_wash = 0.24 * gauss(hypot(x, y - 62.0) / 16.0);
            double rear_zone = curve((y - 36.0) / 36.0);
            double z_fade = curve((z - 3.0) / 10.0);
            double edge_darken = 0.65 + 0.35 * curve((w - X) / 10.0);
            double rib_mask = 1. - 0.30 * ribs * (0.25 + 0.75 * rear_zone);
            base = base * (1. - 0.14 * ribs);
            glow = (V{0.16, 0.68, 0.82} * (core + mid_wash)
                    + V{0.85, 0.97, 1.00} * (1.15 * gauss(rear_d / 11.0)))
                   * rear_zone * z_fade * edge_darken * rib_mask;
            spec = 0.085;
            roughness = 16.0;
        }

        if (z < 1.35 && n.z < -0.55) {
            double sy = y - (maya ? 56.5 : atk ? 60.0 : 54.0);
            base = (op && !rgb) ? V{0.48, 0.49, 0.52} : V{0.024, 0.025, 0.030};
            if (maya) {
                double rib_mask = 0.;
                if (abs(y - 58.) < 24. && X > 11. && X < 26.) {
                    double diag1 = abs(abs(y - 56.) - (X - 6.) * 1.45);
                    if (diag1 > 2.2) rib_mask = 1.;
                }
                double hex_hw = clamp(12.2 - (y - 77.) * 0.20, 4.0, 12.2);
                double rear_hex = rbox(x, y - 92.5, hex_hw, 14.5, 4.5);
                if (rear_hex < 0.) {
                    double hx = abs(remainder(x, 4.2));
                    double hy = abs(remainder(y + (int(floor((x + 2.1) / 4.2)) & 1) * 2.1, 4.2));
                    double cell = hypot(hx, hy);
                    base = (cell > 1.65) ? V{0.15, 0.15, 0.16} : V{0.005, 0.005, 0.008};
                } else if (rib_mask > 0.5) {
                    base = V{0.006, 0.006, 0.009};
                }
                double skate_fl = rbox(X - 15.5, y - 16.0 - 0.30 * X, 8.8, 4.8, 3.2);
                double skate_rear = max(abs(hypot(x, y - 87.5) - 24.8) - 4.1, 91.0 - y);
                double side_dot = hypot(X - 17.5, sy) - 5.2;
                double sensor_ring = rbox(x, sy, 8.2, 10.6, 7.6);
                if (skate_fl < 0. || skate_rear < 0. || side_dot < 0. ||
                    (sensor_ring < 0. && rbox(x, sy, 5.4, 7.8, 4.9) > 0.)) {
                    base = V{0.84, 0.85, 0.87};
                } else if (abs(side_dot - 1.6) < 1.6) {
                    base = V{0.06, 0.06, 0.07};
                }
                if (rbox(x, sy, 5.2, 7.6, 4.7) < 0.) base = V{0.02, 0.022, 0.028};
                if (rbox(x, sy, 2.2, 3.4, 1.4) < 0.) base = V{0.004, 0.006, 0.012};
                if (hypot(x + 0.3, sy - 0.5) < 1.1) base = V{0.18, 0.24, 0.34};
                if (rbox(x, y - 72.5, 4.2, 2.1, 0.9) < 0.) base = X < 1.5 ? V{0.15, 0.15, 0.18} : black;
            } else if (atk) {
                double skate_f = rbox(x, y - 16.0, 22.0, 5.8, 4.4);
                double skate_r = max(abs(hypot(x, y - 86.5) - 24.5) - 4.0, 90.0 - y);
                double sensor_ring = rbox(x, sy, 7.6, 10.0, 7.0);
                if (skate_f < 0. || skate_r < 0. ||
                    (sensor_ring < 0. && rbox(x, sy, 5.2, 7.5, 4.8) > 0.)) {
                    base = V{0.82, 0.83, 0.86};
                }
                if (rbox(x, sy, 5.0, 7.3, 4.6) < 0.) base = V{0.018, 0.020, 0.024};
                if (rbox(x, sy, 2.0, 3.2, 1.4) < 0.) base = V{0.004, 0.006, 0.012};
                if (hypot(x + 0.3, sy - 0.5) < 1.0) base = V{0.15, 0.20, 0.28};
                if (rbox(x + 11.5, sy, 2.4, 3.6, 2.2) < 0.) base = V{0.08, 0.08, 0.10};
                if (rbox(x - 11.5, sy, 2.0, 4.0, 1.0) < 0.) base = V{0.10, 0.10, 0.12};
                if (rbox(x, y - 81.5, 6.2, 3.8, 1.6) < 0.) base = V{0.012, 0.013, 0.016};
            } else {
                double skate_f = rbox(x, y - 14.5, 20.5, 5.0, 4.2);
                double skate_r = max(abs(hypot(x, y - 85.5) - 23.0) - 3.6, 89.0 - y);
                double skate_d = hypot(X - 20.5, y - 84.0) - 4.2;
                double screw = hypot(X - 16.0, y - 92.0) - 1.6;
                double sensor_ring = rbox(x, sy, 7.4, 9.8, 6.9);
                if (skate_f < 0. || skate_r < 0. || skate_d < 0. ||
                    (sensor_ring < 0. && rbox(x, sy, 5.0, 7.3, 4.6) > 0.)) {
                    base = V{0.84, 0.85, 0.88};
                }
                if (screw < 0.) base = V{0.08, 0.08, 0.10};
                if (rbox(x, sy, 4.8, 7.1, 4.4) < 0.) base = V{0.02, 0.022, 0.026};
                if (rbox(x, sy, 2.0, 3.0, 1.4) < 0.) base = V{0.004, 0.006, 0.012};
                if (hypot(x + 0.3, sy - 0.5) < 1.0) base = V{0.15, 0.22, 0.30};
                if (rbox(x + 6.5, y - 72.0, 3.8, 1.9, 0.8) < 0.) base = V{0.10, 0.10, 0.12};
            }
            return base * (0.86 + 0.14 * gauss(x / 22.));
        }
    } else if (h.m == Rubber) {
        base = V{0.016, 0.016, 0.019};
        spec = 0.06;
        roughness = 16.0;
        double phi = atan2(y - wy, z - wz);
        if (maya) {
            double pos = phi * wr - 1.15 * sin(x / whw * 3.1);
            double d = remainder(pos, 3.05);
            ao *= 1. - 0.72 * gauss(d / 0.28);
            spec = 0.09;
            roughness = 22.0;
        } else if (atk) {
            double wave = cos(phi * 52.);
            ao *= 0.62 + 0.38 * curve((wave + 0.18) / 0.36);
            spec = 0.085;
        } else {
            double wave = cos(phi * 40.);
            ao *= 0.62 + 0.38 * curve((wave + 0.20) / 0.40);
        }
        ao *= 0.42 + 0.58 * curve((z - topHeight(wy / len_mm) + 1.5) / 5.0);
    } else if (h.m == HubRing) {
        base = V{0.76, 0.77, 0.80};
        spec = 0.10;
        roughness = 22.0;
        ao *= 0.52 + 0.48 * curve((z - topHeight(wy / len_mm) + 1.5) / 5.2);
    } else if (h.m == Hub) {
        base = V{0.022, 0.023, 0.028};
        spec = 0.04;
        if (rgb) {
            double r_d = hypot(y - wy, z - wz);
            glow = V{0.008, 0.06, 0.09} * curve((r_d - 6.0) / 2.2);
        }
    } else if (h.m == Thumb) {
        base = V{0.015, 0.016, 0.019};
        spec = op ? 0.13 : maya ? 0.11 : 0.095;
        roughness = op ? 26. : 20.;
    } else if (h.m == Cable || h.m == Strain) {
        base = V{0.014, 0.014, 0.017};
        spec = h.m == Strain ? 0.045 : 0.025;
        roughness = 12.;
    }

    V key = V{-0.58, -0.45, 0.90}.norm();
    V fill = V{0.72, 0.22, 0.66}.norm();
    V rim = V{0.15, 0.85, 0.50}.norm();
    double diffuse = 0.24 + 0.48 * sat(n.dot(key)) + 0.24 * sat(n.dot(fill)) + 0.12 * sat(n.dot(rim)) + 0.06 * sat(n.z);

    V refl = n * (2. * n.dot(eye)) - eye;
    double shine = 0.90 * pow(sat(refl.dot(V{-0.48, -0.58, 0.66}.norm())), roughness)
                 + 0.75 * pow(sat(refl.dot(V{0.58, 0.36, 0.73}.norm())), roughness * 1.25)
                 + 0.38 * pow(sat(refl.dot(V{0.10, 0.82, 0.56}.norm())), roughness * 1.4);
    double fresnel = pow(1. - sat(n.dot(eye)), 3.8);

    double ssao = 1.0;
    for (int k = 0; k < 12; k++) {
        double a = 2.4 * k;
        double rad = scale * (0.30 + 0.052 * k * k);
        int i = ix + int(cos(a) * rad), j = iy + int(sin(a) * rad);
        if (i < 0 || j < 0 || i >= W || j >= H) continue;
        auto& other = depth[j * W + i];
        if (other.z < -400) continue;
        V d = other.p - h.p;
        double d2 = d.dot(d);
        if (d2 > 0.002) ssao -= 0.13 * sat(n.dot(d) / sqrt(d2) - 0.06) / (1. + d2 * 0.04);
    }

    V light = (base * diffuse + V{0.95, 0.96, 1.0} * (spec * shine + (0.055 + 0.05 * sat(n.z)) * fresnel)) * ao + glow;
    double grain = (((ix * 2654435761u) ^ (iy * 40503u + iy * 261983u)) % 10001) * 0.0001 - 0.5;
    double floor_bounce = 0.88 + 0.12 * curve(z / 8.0);
    return light * (max(0.28, ssao) * floor_bounce * (1. + 0.016 * grain));
}

int main(int argc, char** argv) {
    if (argc < 6) return 1;
    model = atoi(argv[1]);
    maya = model < 2;
    v2 = model == 1;
    atk = model == 2;
    op = model >= 3;
    rgb = model == 4;

    len_mm = maya ? 124.4 : atk ? 120.6 : 118.2;
    wy = maya ? 25.1 : atk ? 26.5 : 23.1;
    wr = maya ? 10.6 : atk ? 10.2 : 9.8;
    whw = maya ? 4.30 : atk ? 3.70 : 3.55;
    // Wheel dome top calibrated directly to EloShapes Right view (Maya X 31.35, R1 S 31.98, OP1 27.64).
    wz = maya ? 20.65 : atk ? 21.75 : 17.95;

    double az = atof(argv[3]) * pi / 180.;
    double el = atof(argv[4]) * pi / 180.;
    eye = {-cos(az) * cos(el), sin(az) * cos(el), sin(el)};
    rightV = {sin(az), cos(az), 0};
    up = rightV.cross(eye);

    int out_size = atoi(argv[2]);
    int aa = out_size >= 320 ? 2 : 1;
    W = out_size * aa;
    H = W;
    bool zoom = argc > 6;
    center = {0, zoom ? (wy + 16.0) : op ? 44.5 : len_mm * 0.5, zoom ? (wz + 3.0) : 18.0};
    scale = W / (zoom ? 54.0 : op ? 168.0 : 140.0);
    depth.resize(W * H);

    modelMouse();

    ULONG_PTR token;
    Gdiplus::GdiplusStartupInput input;
    Gdiplus::GdiplusStartup(&token, &input, nullptr);
    {
        Gdiplus::Bitmap result(W / aa, H / aa, PixelFormat32bppARGB);
        for (int y = 0; y < H; y += aa) {
            for (int x = 0; x < W; x += aa) {
                V total{};
                int hits = 0;
                for (int j = y; j < y + aa; j++) {
                    for (int i = x; i < x + aa; i++) {
                        auto& h = depth[i + j * W];
                        if (h.z < -400) continue;
                        hits++;
                        total = total + shade(h, i, j);
                    }
                }
                if (!hits) continue;
                if (!zoom && (x == 0 || x == W - aa || y == 0 || y == H - aa)) return 3;
                auto srgb = [&](double v) { return int(255. * pow(sat(v / hits), 1. / 2.2) + 0.5); };
                result.SetPixel(x / aa, y / aa,
                                Gdiplus::Color(255 * hits / aa / aa, srgb(total.x), srgb(total.y), srgb(total.z)));
            }
        }
        CLSID png = {0x557cf406, 0x1a04, 0x11d3, {0x9a, 0x73, 0x00, 0x00, 0xf8, 0x1e, 0xf3, 0x2e}};
        string name = argv[5];
        if (result.Save(wstring(name.begin(), name.end()).c_str(), &png, nullptr) != Gdiplus::Ok) return 2;
    }
    Gdiplus::GdiplusShutdown(token);
    return 0;
}
