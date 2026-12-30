// Offline parametric mouse models and orthographic studio renderer. Units in mm.
// Original procedural geometry for the supported mouse shells and surface details.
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

// A curve sampled once and blurred, so its slope and curvature are continuous.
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
    float gap = -1;  // interpolated gap value: positive inside the Maya's open nose wedge
};
vector<Hit> depth;

struct Vertex {
    V p, n, s;
    double gap;
};
double vertexGap;  // set by a surface function for the vertex it has just returned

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
            h = {(float)z, a.p * w0 + b.p * u + c.p * v, n.dot(eye) < 0 ? n * (-1) : n, mat,
                 (float)(a.gap * w0 + b.gap * u + c.gap * v)};
        }
    }
}

template <typename F>
void mesh(Mat m, int nu, int nv, F fun, bool wrap_u = false) {
    vector<Vertex> grid((nu + 1) * (nv + 1));
    vector<V> pos((nu + 1) * (nv + 1));
    vector<double> gaps((nu + 1) * (nv + 1));
    for (int j = 0; j <= nv; j++) {
        double v = double(j) / nv;
        for (int i = 0; i <= nu; i++) {
            double u = (wrap_u && i == nu) ? 0. : double(i) / nu;
            vertexGap = -1.;
            pos[j * (nu + 1) + i] = fun(u, v);
            gaps[j * (nu + 1) + i] = vertexGap;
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
            grid[j * (nu + 1) + i] = {p, n, project(p), gaps[j * (nu + 1) + i]};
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
// Maya X / V2 tuning. All lengths in mm; y runs from the nose (0) to the tail.
// The shell is one implicit surface (see mayaInside), so these are the only numbers
// to tune against photos.
// -----------------------------------------------------------------------------
namespace mx {
constexpr double length = 124.0;
// Side profile, centre line. Each side of the hump falls as drop = a*u^2 + b*u^4.
constexpr double humpZ = 40.0, humpY = 62.0;
constexpr double riseA = 37.9, riseB = -12.4;   // towards the nose, u = 1 at the nose
constexpr double noseRound = 2.2, noseRoundLen = 3.0;  // extra drop that rounds the button lip
constexpr double fallA = 18.1, fallB = 11.9, fallLen = 60.0;  // towards the tail, a near-circular arc
// Base: flat, rising slowly from slantFrom to a tail edge slantZ high; the rise is confined
// to within slantRun of the rear outline.
constexpr double slantRun = 11.5, slantZ = 7.2, slantFrom = 90.0, slantExp = 1.7;
// Height of the widest point of the cross-section (ends at the lip and at the tail tip).
constexpr double noseBellyZ = 11.8, midBellyZ = 11.0, tailBellyZ = 7.3, tailBellyY = 90.0;
// Section roundness: 2 = elliptical, higher = squarer.
constexpr double noseSquare = 3.3, bodySquare = 3.6, tailSquare = 2.2;
constexpr double baseSquare = 7.0, tailBaseSquare = 4.2, baseTuck = 0.15;
// Plan view (orthographic maker drawing: 62 mm in front, 64 mm at the rear).
constexpr double halfW = 31.0;
constexpr double swell = 1.15, swellY = 91.0, swellLen = 14.0;
constexpr double noseLen = 18.2, noseExp = 2.45, noseFull = 1.2;   // blunt V: noseFull near 1 = straighter
constexpr double noseBlunt = 0.55;    // flattens the very tip of the V
constexpr double tailLen = 42.0, tailExp = 2.5, tailFull = 2.0;
// Lower nose: leans back under the lip, easing in over 3 mm around chinTopZ.
constexpr double chinTopZ = 10.2, chinLean = 0.50, chinHeel = 2.6, chinHeelZ = 3.6;
// Front slit: hangs under the button seam at a constant height, then closes towards gapEndY.
constexpr double gapSlit = 1.4, gapEndY = 12.0, gapTaper = 4.0;
constexpr double gapDepth = 1.6;
// Two shell-coloured ribs per side cross the slit.
constexpr double ribInner = 12.5, ribOuter = 20.5, ribHalfW = 0.45;
// The button lip the seam starts from, at the nose.
constexpr double lipZ = 11.5, lipRise = 0.31;
// Button seam: leaves the gap, climbs the shoulder (parabola through the three heights).
constexpr double seamY0 = 13.0, seamZ0 = 17.3, seamSlope = 0.435, seamBend = -0.00446;
constexpr double seamRearY = 58.0, seamRearSweep = 7.0, seamRearHalfW = 27.0;
constexpr double seamCorner = 0.8;
constexpr double bridgeHalfW = 4.7, bridgeDepth = 0.9;
// Wheel and its slot.
constexpr double wheelY = 23.6, wheelZ = 20.9, wheelR = 10.3, wheelHalfW = 4.5;
constexpr double slotHalfW = 4.8, slotHalfL = 10.0;
// Side buttons: centre y, z, half length, half height, slope, end taper, shear,
// front-end radius, rear-end radius. The ends that face each other are the crisp ones.
constexpr double sideFront[9] = {46.8, 22.4, 8.8, 2.9, 0.23, 0.34, 0.0, 2.8, 0.85};
constexpr double sideRear[9] = {67.1, 24.8, 8.5, 3.1, -0.01, 0.0, 0.26, 0.85, 2.8};
constexpr double sideOut = 1.5, sideBevel = 0.8;
// Side wordmark (left edge, bottom, width of one unit, letter height) and light slit.
constexpr double logoY = 16.2, logoZ = 8.0, logoUnit = 3.1, logoSize = 3.0;
constexpr double slitY = 22.5, slitZ = 5.3, slitHalf = 2.7;
// Base band round the foot, climbing slowly to the tail tip from bandRiseFrom.
constexpr double baseBand = 2.8, bandRise = 4.3, bandRiseFrom = 88.0, bandRiseExp = 1.7;
// Wheel tread: one wave running round the tyre with curled ends.
constexpr double treadPitch = 5.6, treadSwing = 2.8, treadCurl = -0.65;
}  // namespace mx

double mayaTopZ(double y) {
    static const Smooth smooth(.012, [](double t) {
        double at = t * mx::length;
        if (at <= mx::humpY) {
            double u = (mx::humpY - at) / mx::humpY;
            return mx::humpZ - mx::riseA * u * u - mx::riseB * u * u * u * u
                   - mx::noseRound * sq(sat(1. - at / mx::noseRoundLen));
        }
        double u = (at - mx::humpY) / mx::fallLen;
        return mx::humpZ - mx::fallA * u * u - mx::fallB * u * u * u * u;
    });
    return smooth(y / mx::length);
}

double mayaBellyZ(double y) {
    return mx::noseBellyZ + (mx::midBellyZ - mx::noseBellyZ) * curve(y / 26.)
           + (mx::tailBellyZ - mx::midBellyZ) * curve((y - mx::tailBellyY) / (mx::length - mx::tailBellyY));
}

double mayaHalfW(double y) { return mx::halfW + mx::swell * gauss((y - mx::swellY) / mx::swellLen); }

// Plan outline: the flank width closed by the nose and tail arcs.
double mayaOutline(double y) {
    double e = 0., n = 1., a = 1.;
    if (y <= 0. || y >= mx::length) return 0.;
    if (y < mx::noseLen) {
        e = (1. - y / mx::noseLen) * (1. - mx::noseBlunt / mx::noseLen); n = mx::noseExp; a = mx::noseFull;
    } else if (y > mx::length - mx::tailLen) {
        e = (y - (mx::length - mx::tailLen)) / mx::tailLen; n = mx::tailExp; a = mx::tailFull;
    } else {
        return mayaHalfW(y);
    }
    return mayaHalfW(y) * pow(max(0., 1. - pow(e, n)), 1. / a);
}

// Height of the underside at (x, y).
double mayaBaseZ(double x, double y) {
    if (y <= mx::slantFrom) return 0.;
    double rise = pow(sat((y - mx::slantFrom) / (mx::length - mx::slantFrom)), mx::slantExp);
    double f = pow(abs(x) / mayaHalfW(y), mx::tailFull);
    double rearY = mx::length - mx::tailLen + mx::tailLen * pow(max(0., 1. - f), 1. / mx::tailExp);
    return mx::slantZ * rise * sq(sat(1. - (rearY - y) / mx::slantRun));
}

double mayaSeamZ(double y) {
    y = max(0., y);
    double lip = mx::lipZ + mx::lipRise * y;
    double d = y - mx::seamY0;
    double shoulder = mx::seamZ0 + mx::seamSlope * d + mx::seamBend * d * (d - 20.);
    return smax(lip, shoulder, 1.5);
}

// How far the lower nose sits back at height z, with no corner where it starts.
double mayaLean(double z) {
    constexpr double ease = 3.;
    double s = max(0., mx::chinTopZ + .5 * ease - z);
    s = s < ease ? s * s / (2. * ease) : s - .5 * ease;
    return mx::chinLean * s + mx::chinHeel * sq(sat((mx::chinHeelZ - z) / mx::chinHeelZ));
}

// The whole Maya shell: x/outline and height T (0 = widest, 1 = crest or base),
// joined as (x/W)^m + T^m <= 1.
bool mayaInside(V p) {
    if (p.z < mayaBaseZ(p.x, p.y)) return false;  // flat plate, rising under the tail
    double w = mayaOutline(p.y - (p.y < 30. ? mayaLean(p.z) : 0.));
    if (w <= 0.) return false;
    double zs = mayaBellyZ(p.y), t, m;
    if (p.z > zs) {
        t = (p.z - zs) / max(.02, mayaTopZ(p.y) - zs);
        m = mix_d(mx::noseSquare, mx::bodySquare, curve(p.y / 34.));
        m = mix_d(m, mx::tailSquare, curve((p.y - 36.) / 80.));
    } else {
        t = (zs - p.z) / (zs * (1. + mx::baseTuck));
        m = mix_d(mx::baseSquare, mx::tailBaseSquare, curve((p.y - 70.) / 40.));
    }
    return pow(abs(p.x) / w, m) + pow(t, m) <= 1.;
}

// Side button outline in (y, z); negative inside.
double mayaSideSDF(int k, double y, double z) {
    const double* b = k == 0 ? mx::sideFront : mx::sideRear;
    double u = y - b[0], v = z - b[1] - u * b[4];
    u -= b[6] * v;
    return rbox(u, v, b[2] + b[5] * v, b[3], u < 0. ? b[7] : b[8]);
}

double mayaSideSocket(double y, double z) {
    double d = min(mayaSideSDF(0, y, z), mayaSideSDF(1, y, z));
    return 0.7 * curve((0.55 - d) / 0.45);
}

// -----------------------------------------------------------------------------
// Analytic shell profile curves (t = 0 nose -> 1 rear).
// Built from published manufacturer L x W x H specifications:
//   (The LAMZU Maya X / V2 has its own surface; see namespace mx above.)
//   ATK VXE R1 S:           120.6 x 64.1 x 37.6 mm (rear-shifted hump, flatter straight flanks)
//   Endgame Gear OP1 8K/RGB: 118.2 x 60.5 x 37.2 mm (narrow flat flanks, rear-shifted hump)
// -----------------------------------------------------------------------------

double halfWidthAnalytic(double t) {
    t = sat(t);
    double max_hw, front_w, waist, swell, front_len, rear_len, p_front, p_rear;
    if (atk) {
        max_hw = 32.35; front_w = 30.2; waist = 0.25; swell = 2.15;
        front_len = 0.13; rear_len = 0.26; p_front = 2.35; p_rear = 2.15;
    } else {
        max_hw = 30.65; front_w = 27.9; waist = 0.35; swell = 2.75;
        front_len = 0.12; rear_len = 0.27; p_front = 2.35; p_rear = 2.18;
    }
    double body = front_w
                - waist * gauss((t - 0.44) / 0.13)
                + swell * gauss((t - 0.72) / 0.14);
    body = min(body, max_hw);
    // Superelliptic front and rear caps join the flanks with zero slope and round smoothly at the tips.
    double nose_cap = (t < front_len) ? sqrt(max(0., 1.0 - pow((front_len - t) / front_len, p_front))) : 1.0;
    double rear_cap = (t > 1.0 - rear_len) ? sqrt(max(0., 1.0 - pow((t - (1.0 - rear_len)) / rear_len, p_rear))) : 1.0;
    return body * nose_cap * rear_cap;
}

// Blurred along the angle that rounds the two ends, where the width leaves 0 in a straight line.
double halfWidth(double t) {
    if (maya) return mayaHalfW(sat(t) * len_mm);
    static const Smooth smooth(.028, [](double v) { return halfWidthAnalytic(.5 - .5 * cos(v * pi)); });
    return max(0., smooth(acos(clamp(1. - 2. * t, -1., 1.)) / pi));
}

// Pure shell dorsal height (mm), wheel excluded.
double topHeightAnalytic(double t) {
    t = sat(t);
    double peak, t_peak, z_nose, z_rear, e_front, e_rear;
    if (atk) {
        peak = 37.6; t_peak = 0.58; z_nose = 15.2; z_rear = 7.6; e_front = 0.88; e_rear = 1.32;
    } else {
        peak = 37.2; t_peak = 0.60; z_nose = 13.0; z_rear = 8.8; e_front = 0.90; e_rear = 1.34;
    }
    if (t <= t_peak) {
        double u = pow(sat(t / t_peak), e_front);
        return z_nose + (peak - z_nose) * sin(0.5 * pi * u);
    }
    double u = pow(sat((t - t_peak) / (1.0 - t_peak)), e_rear);
    return z_rear + (peak - z_rear) * cos(0.5 * pi * u);
}

double topHeight(double t) {
    if (maya) return mayaTopZ(sat(t) * len_mm);
    static const Smooth smooth(.035, topHeightAnalytic);
    return smooth(t);
}

// Lower edge height z_bot(t): flat base at 0.0 mm. Front chin and rear heel bevels come from
// frontNoseInset / rearHeelInset below to avoid double-cutting the underside.
double botHeight(double t) {
    t = sat(t);
    double front = 0., rear = 0.;
    if (atk) {
        if (t < 0.012) front = 2.6 * sq(1. - t / 0.012);
        if (t > 0.985) rear = 1.8 * sq((t - 0.985) / 0.015);
    } else {
        if (t < 0.012) front = 2.4 * sq(1. - t / 0.012);
        if (t > 0.985) rear = 2.0 * sq((t - 0.985) / 0.015);
    }
    return max(front, rear);
}

// Analytic cross-section half-width fraction as a function of polar angle a in [0, pi]
// (0 = rounded dome crest, pi = flat base center).
double crossWidthAnalytic(double a) {
    a = clamp(a, 0., pi);
    double hf = 0.5 + 0.5 * cos(a);
    double p_dome = atk ? 0.96 : 0.95;
    double flank_taper = atk ? 0.04 : 0.06;
    double base_r = atk ? 0.12 : 0.11;
    double upper = pow(max(0., sin(a)), p_dome) * (1.0 + 0.03 * gauss((hf - 0.72) / 0.22));
    double lower = (1.0 - flank_taper * sat((hf - 0.16) / 0.42)) * pow(sat(hf / base_r), 0.34);
    double w_blend = curve((hf - 0.28) / 0.32);
    double cw = lower * (1.0 - w_blend) + upper * w_blend;
    if (hf < 0.008) cw *= sqrt(max(0., hf / 0.008));
    return min(1.0, cw);
}

double crossWidthAtAngle(double a) {
    static const Smooth smooth(.05, [](double u) { return crossWidthAnalytic(u * pi); });
    // Keep the lower base corner crisp where the flank turns onto the flat plate.
    double u = sat(a / pi), keep = curve((u - .86) / .08);
    return smooth(u) * (1. - keep) + crossWidthAnalytic(a) * keep;
}

double crossWidthFrac(double hf) {
    hf = sat(hf);
    return crossWidthAtAngle(acos(clamp(2. * hf - 1., -1., 1.)));
}

// Smooth analytic front nose overhang and rear heel bevel tuck profiles.
double frontNoseInset(double z, double t) {
    if (t >= 0.08) return 0.;
    double fade_t = curve((0.08 - t) / 0.08);
    double depth = atk ? 5.0 : 4.8;
    double z_top = atk ? 14.5 : 12.0;
    return depth * fade_t * pow(sat((z_top - z) / z_top), 1.35);
}

double rearHeelInset(double z, double t) {
    if (t <= 0.78) return 0.;
    double fade_t = curve((t - 0.78) / 0.22);
    double depth = atk ? 4.5 : 5.4;
    double z_top = atk ? 7.8 : 9.0;
    return depth * fade_t * pow(sat((z_top - z) / z_top), 1.45);
}

// Unified closed signed distance to the LMB/RMB trigger paddle perimeter.
// Negative = on the trigger blade, 0 = the single continuous seam/overhang lip, positive = main body shell.
// Using ONE closed SDF for both shellCore() relief and shade() ink guarantees every top, side, front,
// and center line meets seamlessly at every corner from every angle.
double triggerLipZ(double x, double y) {
    double X = abs(x);
    if (maya) return mayaSeamZ(y);
    if (atk) {
        // High front lip (~14.5 mm) rising subtly toward the cheeks and rear.
        return 14.5 + 0.115 * max(0., y - 2.0) + 1.10 * sq(sat((X - 16.0) / 14.0));
    }
    // OP1 8K / RGB: gentle flat-bottomed lip (~11.3 mm) sweeping up into straight guide walls.
    return 11.3 + 0.110 * max(0., y - 2.0) + 0.90 * sq(sat((X - 13.0) / 12.0));
}

// Returns signed distance to the nearest trigger paddle (LMB or RMB) on the upper shell.
// Also sets *on_front_lip to [0..1] indicating proximity to the lower overhanging front lip.
double triggerPaddleSDF(double x, double y, double z, double w, double* on_front_lip = nullptr) {
    double X = abs(x);
    double z_lip = triggerLipZ(x, y);
    double d_lip = z_lip - z;

    if (maya) {
        // One closed outline per button: centre split, rear seam, and the side seam
        // (mayaSeamZ) that alone forms the outer edge and the front lip.
        double d_rear = y - (mx::seamRearY - mx::seamRearSweep * sq(x / mx::seamRearHalfW));
        double d_inner = mx::bridgeHalfW * curve((wy + 4. - y) / 2.) - X;
        double d = smax(smax(d_rear, d_lip, mx::seamCorner), d_inner, 0.8);
        if (on_front_lip) *on_front_lip = 0.;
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

    double slot_hw = atk ? 4.40 : 4.15;
    double slot_hl = atk ? 9.9 : 9.2;
    double slot_d = rbox(x, y - wy, slot_hw, slot_hl, 2.2);
    if (slot_d < 1.0) {
        drop += 7.8 * curve((1.0 - slot_d) / 1.45);
    }

    if (atk && y < wy - 8.2 && X < 4.35) {
        drop += 0.28 * curve((wy - 8.2 - y) / 2.0);
    }
    if (atk) {
        double finger_c = gauss((X - 15.0) / 6.5);
        drop += 0.32 * finger_c * curve((46. - y) / 16.) * curve((y - 2.) / 5.);
    }

    // Carve the ONE closed trigger paddle seam groove cleanly into the shell surface.
    if (y < 60.0 && z > triggerLipZ(x, y) - 2.0) {
        double lip_w = 0.;
        double pd = triggerPaddleSDF(x, y, z, w, &lip_w);
        double seam = abs(pd);
        if (seam < 1.4) {
            double groove_d = (atk ? 0.68 : 0.64) + 0.22 * lip_w;
            drop += groove_d * gauss(seam / 0.44);
        }
    }
    return drop;
}

// Smooth cross-section point from (u, v) using monotone C1 profile curves.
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
    double xx = side_sign * x_mag;

    // Front nose overhang and rear heel bevel tuck.
    y += frontNoseInset(z, t);
    y -= rearHeelInset(z, t);

    // Carve real 3D trigger undercut step directly from the SAME closed triggerPaddleSDF as the seam ink!
    if (y < 24.0 && z > triggerLipZ(xx, y) - 2.2) {
        double lip_w = 0.;
        double pd = triggerPaddleSDF(xx, y, z, w, &lip_w);
        if (lip_w > 0.01 && abs(pd) < 1.2) {
            double front_w = curve((11.5 - y) / 8.0);
            double band = curve((0.95 - abs(pd)) / 0.45);
            y += (atk ? 2.25 : 1.15) * band * lip_w * front_w;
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
        double lo = 0., hi = 40.;
        for (int i = 0; i < 30; i++) {
            double mid = .5 * (lo + hi);
            (mayaInside({mid, y, z}) ? lo : hi) = mid;
        }
        x_mag = lo;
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

// Height of the front slit at y.
double mayaSlit(double y) {
    return mx::gapSlit * curve((mx::gapEndY - y) / mx::gapTaper);
}

// Positive inside the narrow slit under the button seam.
double mayaGap(double x, double y, double z) {
    double slit = mayaSlit(y), seam = mayaSeamZ(y);
    if (slit <= 0.) return -1.;
    return min({z - (seam - slit), seam - z, (abs(x) - mx::bridgeHalfW - .3) * .8}) - max(0., .1 - .2 * slit);
}

// Maya surface: rays cast from a spine inside the body (hemisphere fans at both ends),
// then the seam groove, wheel well and centre channel pressed in.
V mayaCore(double u, double v) {
    constexpr double front = .34, rear = .26, y0 = 20., y1 = mx::length - mx::tailLen;
    double th = (u - .5) * 2. * pi, beta = .5 * pi, y = y0;
    if (v < front) beta *= v / front;
    else if (v > 1. - rear) { beta *= 1. + (v - (1. - rear)) / rear; y = y1; }
    else y = y0 + (y1 - y0) * (v - front) / (1. - front - rear);
    double sb = (v <= 0. || v >= 1.) ? 0. : sin(beta);
    // The spine ends level with the tail tip so the mesh pole sits on that edge.
    V o{0., y, mix_d(mayaBellyZ(y), mx::tailBellyZ, curve((y - 45.) / (y1 - 45.)))};
    V dir{u == 0. || u == 1. || abs(u - .5) < 1.e-9 ? 0. : sb * sin(th), -cos(beta), sb * cos(th)};
    double lo = 0., hi = 140.;
    for (int i = 0; i < 32; i++) {
        double mid = .5 * (lo + hi);
        (mayaInside(o + dir * mid) ? lo : hi) = mid;
    }
    V p = o + dir * lo;
    double X = abs(p.x);

    if (p.y < 66. && p.z > mayaSeamZ(p.y) - 2.) {
        double seam = abs(triggerPaddleSDF(p.x, p.y, p.z, 0.));
        if (seam < 1.6 && rbox(p.x, p.y - wy, mx::slotHalfW, mx::slotHalfL, 2.2) > .8)
            p = o + dir * (lo - 0.3 * gauss(seam / 0.42));
    }

    double top = curve((p.z - mayaBellyZ(p.y) - 0.6) / 1.5);
    if (top > 0.) {
        double drop = 0.;
        double slot_d = rbox(p.x, p.y - wy, mx::slotHalfW, mx::slotHalfL, 2.2);
        if (slot_d < 1.0) drop += 7.0 * curve((1.0 - slot_d) / 1.45);
        drop += mx::bridgeDepth * curve((mx::bridgeHalfW + .25 - X) / .6) * curve((wy + .5 - p.y) / 4.8)
                * curve((p.y - 1.) / 9.);
        p.z -= drop * top;
    }

    // Slit under each button lip: pressed back, and painted dark from the unpressed position.
    double g = p.y < mx::gapEndY ? mayaGap(p.x, p.y, p.z) : -1.;
    vertexGap = max(-1., g);
    if (g > 0.) p.y += mx::gapDepth * curve(g / 0.5) * curve((13. - p.y) / 6.);
    return p;
}

V shell(double u, double v) {
    V p = maya ? mayaCore(u, v) : shellCore(u, v);
    if (maya) {
        if (p.x < -12. && p.y > 30. && p.y < 82.) p.x += mayaSideSocket(p.y, p.z);
        return p;
    }
    if (p.x < -12.0 && p.y > 28.0 && p.y < 76.0) {
        double recess = sideButtonSocket(p.y, p.z);
        if (recess > 0.) p.x += recess;
    }
    return p;
}

// Maya side buttons: rounded pads following mayaSideSDF, standing off the flank.
void addMayaSideButton(int k) {
    const double* b = k == 0 ? mx::sideFront : mx::sideRear;
    mesh(Thumb, 160, 36, [=](double u, double v) {
        double ang = u * 2. * pi, dy = cos(ang), dz = sin(ang) * .6;
        double lo = 0., hi = 14.;
        for (int it = 0; it < 24; it++) {
            double mid = .5 * (lo + hi);
            (mayaSideSDF(k, b[0] + dy * mid, b[1] + dz * mid + dy * mid * b[4]) < 0. ? lo : hi) = mid;
        }
        double frac, off;
        if (v < .6) {
            frac = v / .6 * .82;
            off = mx::sideOut + .25 * (1. - sq(v / .6));
        } else if (v < .85) {
            double a = (v - .6) / .25 * .5 * pi;
            frac = .82 + .18 * sin(a);
            off = mx::sideOut - mx::sideBevel * (1. - cos(a));
        } else {
            double s = (v - .85) / .15;
            frac = 1.;
            off = (mx::sideOut - mx::sideBevel) * (1. - s) - 1.2 * s;
        }
        frac = max(frac, 1.e-3);  // keeps a usable normal at the centre
        double ly = dy * lo * frac;
        double y = b[0] + ly, z = b[1] + dz * lo * frac + ly * b[4];
        double sx = leftFlankX(y, z), e = .4;
        double nx_y = -(leftFlankX(y + e, z) - leftFlankX(y - e, z)) / (2. * e);
        double nx_z = -(leftFlankX(y, z + e) - leftFlankX(y, z - e)) / (2. * e);
        return V{sx, y, z} + V{-1., -nx_y, -nx_z}.norm() * off;
    }, true);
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

// Distance on the Maya tyre from the tread groove; s runs round the wheel, x across it (mm).
double mayaTread(double s, double x) {
    constexpr int N = 240;
    static const vector<V> wave = [] {
        vector<V> w(N);
        for (int i = 0; i < N; i++) {
            double a = (double(i) / N - .5) * 4. * pi;  // two periods, so the ends join
            w[i] = {mx::treadSwing * sin(a), mx::treadPitch * a / (2. * pi) + mx::treadCurl * sin(2. * a), 0};
        }
        return w;
    }();
    s -= mx::treadPitch * floor(s / mx::treadPitch + .5);
    double best = 1.e9;
    for (const V& q : wave) best = min(best, sq(x - q.x) + sq(s - q.y));
    return sqrt(best);
}

void modelMouse() {
    mesh(Shell, maya ? 720 : 240, maya ? 760 : 272, shell, true);

    double wheel_y = wy;
    double inner_r = atk ? 7.35 : maya ? 7.00 : 6.75;
    double rim_r = atk ? 9.50 : maya ? 8.85 : 8.40;
    double hub_hw = atk ? 3.56 : maya ? 4.10 : 3.45;

    mesh(Rubber, 48, 320, [=](double u, double v) {
        double a = (u - 0.5) * pi;
        double phi = v * 2. * pi;
        double xn = sin(a);
        double crown = wr - (maya ? 0.82 : 0.40) * pow(abs(xn), 2.4);
        double r = crown;
        if (maya) {
            r -= 0.34 * gauss(mayaTread(phi * wr, xn * whw) / 0.3) + 0.14 * gauss((abs(xn) - 0.90) / 0.045);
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

    for (int k = 0; k < 2; k++) maya ? addMayaSideButton(k) : addSideButton(k);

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

// Distance in from the edge of the flat plate (the lower nose sits back from the outline).
double mayaPlateEdge(double x, double y) {
    double back = y < 30. ? mayaLean(0.) : 0.;
    return mayaOutline(y - back) * .94 - abs(x);
}

// Maya underside: feet, sensor ring, honeycomb, controls and struts (u = x, y from the nose).
V shadeMayaBase(double x, double y) {
    double X = abs(x);
    V pad{0.86, 0.87, 0.89}, frame{0.018, 0.019, 0.022}, floorCol{0.075, 0.078, 0.088};
    double edge = mayaPlateEdge(x, y);
    double rearIn = y - (91. + 17.5 * pow(max(0., 1. - sq(x / 27.)), 1.5));
    // Feet. Front pair hug the front corners; the rear one is a crescent.
    double front = smax(smax(2.0 - edge, 8.0 - X, 4.), smax(8.5 - y, y - (27.5 - 0.22 * (X - 8.)), 4.), 4.);
    // Its outer edge is the tail arc drawn a little smaller.
    double arc = mx::length - mx::tailLen
                 + mx::tailLen * pow(max(0., 1. - sq(x / 30.)), 1. / mx::tailExp) - 10.;
    double rear = smax(smax(2.0 - edge, -rearIn, 5.), smax(92. - y, y - arc, 3.), 3.);
    double dot = hypot(X - 18.8, y - 60.) - 4.2;
    double ring = rbox(x, y - 60., 8.6, 9.8, 6.5), well = rbox(x, y - 60., 4.6, 7.0, 4.0);
    if (front < 0. || rear < 0. || dot < 0. || (ring < 0. && well > 0.)) return pad;
    if (well < 0.) {
        if (rbox(x, y - 60., 2.2, 3.6, 1.8) < 0.) return V{0.20, 0.23, 0.30};
        return V{0.012, 0.014, 0.018};
    }
    // Honeycomb window ahead of the crescent.
    if (X < 10.5 - 5.5 * sq(sat((y - 90.) / 18.)) && y > 77. && rearIn < -1.4) {
        const double p = 4.2, q = p * sqrt(3.);
        double ax = remainder(x, p), ay = remainder(y, q);
        double bx = remainder(x - p / 2, p), by = remainder(y - q / 2, q);
        if (ax * ax + ay * ay > bx * bx + by * by) { ax = bx; ay = by; }
        double hex = max(abs(ax), abs(ax) * .5 + abs(ay) * .866);
        return hex > 1.6 ? V{0.34, 0.28, 0.08} : V{0.006, 0.006, 0.008};
    }
    if (hypot(x, y - 45.) < 2.3) return V{0.012, 0.012, 0.014};                 // DPI button
    if (hypot(x, y - 45.) < 4.0) return frame;
    if (rbox(x, y - 74.5, 1.6, 1.0, 0.3) < 0.) return V{0.30, 0.30, 0.32};        // switch
    if (rbox(x, y - 74.5, 4.6, 2.8, 1.0) < 0.) return frame;
    // Struts and the raised frame.
    double strut = min({seg2d(X, y, 19., 60., 9.5, 27.), seg2d(X, y, 19., 60., 25.5, 36.),
                        seg2d(X, y, 19., 60., 25.5, 86.), seg2d(X, y, 19., 60., 11., 77.),
                        seg2d(X, y, 8., 51., 19., 60.), seg2d(X, y, 8., 69., 19., 60.)});
    if (strut < 1.1 || dot < 2.0 || ring < 1.6 || edge < 2.0) return frame;
    return floorCol;
}

V shade(Hit h, int ix, int iy) {
    double x = h.p.x, y = h.p.y, z = h.p.z, X = abs(x), t = y / len_mm;
    V n = h.n, base = black, glow{};
    double spec = 0.045, roughness = 11.0, ao = 1.0;

    if (h.m == Shell) {
        if (rgb)       base = V{0.036, 0.041, 0.048};
        else if (atk)  { base = V{0.026, 0.027, 0.032}; spec = 0.056; }
        else if (v2)   base = V{0.53, 0.36, 0.78};
        else if (maya) base = V{0.93, 0.935, 0.945};
        else           base = V{0.78, 0.79, 0.81};

        double height = topHeight(t), w = halfWidth(t);

        double slot_hw = maya ? mx::slotHalfW : atk ? 4.40 : 4.15;
        double slot_hl = maya ? mx::slotHalfL : atk ? 9.9 : 9.2;
        double slot_d = rbox(x, y - wy, slot_hw, slot_hl, 2.2);
        if (maya && y > wy && z > height * 0.45 && slot_d < 1.2) {
            // The rear wall of the wheel well stays in shadow.
            double lit = 1. - (1. - curve(slot_d / 1.2)) * curve((y - wy) / 6.);
            base = base * lit + V{0.007, 0.007, 0.009} * (1. - lit);
            ao *= 0.3 + 0.7 * lit;
        }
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
            double half_w = maya ? 0.2 : 0.34 + (atk ? 0.22 : 0.12) * lip_w;
            if (maya && slot_d < 0.9) half_w = -1.;  // the split stops at the wheel slot
            if (seam < half_w + 0.9) {
                double ink = curve((half_w - seam) / 0.16);
                V ink_col = atk ? V{0.004, 0.004, 0.006}
                            : v2 ? V{0.13, 0.075, 0.23}
                            : maya ? V{0.20, 0.21, 0.23} : V{0.012, 0.012, 0.016};
                base = base * (1. - ink) + ink_col * ink;
                spec = spec * (1. - ink) + 0.008 * ink;
                if (half_w > 0.)
                    ao *= 1. - (atk ? 0.62 : maya ? 0.16 : 0.44) * gauss(seam / (maya ? 0.36 : 0.50 + 0.24 * lip_w));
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

        if (maya) {
            // Band round the foot: dark on the white shell, a deeper shade on the V2.
            // At the front it rises into the USB-C housing, up to the level of the slit.
            double floorZ = mayaBaseZ(x, y);
            // Under the tail the band ends on the slant's own edge, so the tip reads as one line.
            double rise = pow(sat((y - mx::bandRiseFrom) / (mx::length - mx::bandRiseFrom)), mx::bandRiseExp);
            double edgeZ = max(mx::baseBand + mx::bandRise * rise + 0.8 * curve((16. - y) / 14.)
                               + (y < 14. ? 7.3 * curve((7.4 - X) / 2.2) : 0.), floorZ + 0.3);
            double band = curve((edgeZ - z) / 0.25 + .5);
            V col = v2 ? V{0.36, 0.25, 0.55} : V{0.022, 0.023, 0.027};
            base = base * (1. - band) + col * band;
            spec = spec * (1. - band) + 0.025 * band;
        } else if (z < 0.85) {
            base = (op && !rgb) ? V{0.032, 0.033, 0.038} : V{0.018, 0.019, 0.022};
            spec = 0.025;
        }
        // Front USB-C port recess.
        if (!op && y < 7.5) {
            double ud = rbox(x, z - (maya ? 6.2 : 5.6), maya ? 4.5 : 4.4, maya ? 1.7 : 2.0, 1.4);
            if (maya && ud >= 0. && ud < .5) {
                base = V{0.34, 0.35, 0.38};
            } else if (ud < 0.) {
                base = V{0.005, 0.005, 0.007};
                spec = 0.006;
            } else if (atk && ud < 0.55) {
                base = base * 0.45 + V{0.075, 0.078, 0.088} * 0.55;
            }
        }
        // OP1 front oval cable exit pocket.
        if (op && y < 6.0 && rbox(x, z - 5.4, 4.3, 1.9, 1.6) < 0.) {
            base = V{0.014, 0.015, 0.018};
            spec = 0.010;
        }

        // Maya X / V2 crisp SDF LAMZU side wordmark + cyan indicator slit.
        if (maya && x < 0 && y > mx::logoY - 1. && y < mx::logoY + 17. && z > mx::slitZ - 1.6 && z < mx::logoZ + 4.5) {
            if (rbox(y - mx::slitY, z - mx::slitZ, mx::slitHalf, 0.48, 0.45) < 0.) {
                return V{0.16, 0.80, 0.98};
            }
            double u_logo = (y - mx::logoY) / mx::logoUnit;
            double v_logo = (z - mx::logoZ) / mx::logoSize;
            if (u_logo >= -0.1 && u_logo <= 5.25 && v_logo >= -0.1 && v_logo <= 1.1) {
                double ld = lamzuLogoDist(u_logo, v_logo);
                double ink = curve((0.11 - ld) / 0.05);
                if (ink > 0.) {
                    // Maya X fades bronze to black along the word; V2 fades white to gold.
                    double along = curve((u_logo - 1.6) / 3.4);
                    V mark = v2 ? V{0.93, 0.90, 0.96} * (1. - along) + V{0.80, 0.55, 0.16} * along
                                : V{0.62, 0.34, 0.05} * (1. - along) + V{0.05, 0.035, 0.02} * along;
                    base = base * (1. - ink) + mark * ink;
                }
            }
        }

        // Endgame Gear OP1 8K crisp geometric emblem on front-left flank.
        if (op && !rgb && x < 0 && y > 11.0 && y < 24.0 && z > 5.0 && z < 12.5) {
            double ink = curve((.10 - eggLogoDist(y - 12.8, z - 6.3)) / .20);
            base = base * (1. - ink) + V{0.03, 0.03, 0.035} * ink;
        }

        if (x < -12.0 && y > 30.0 && y < 82.0) {
            ao *= 1. - 0.45 * (maya ? mayaSideSocket(y, z) : sideButtonSocket(y, z));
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

        if (maya && n.z < -0.55 && (z < 0.04 || (z < 0.5 && mayaPlateEdge(x, y) < 1.))) return shadeMayaBase(x, y) * (0.86 + 0.14 * gauss(x / 22.));
        if (!maya && z < 1.35 && n.z < -0.55) {
            double sy = y - (atk ? 60.0 : 54.0);
            base = (op && !rgb) ? V{0.48, 0.49, 0.52} : V{0.024, 0.025, 0.030};
            if (atk) {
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
            ao *= 1. - 0.6 * gauss(mayaTread(phi * wr, x) / 0.34);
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
    // The white shell gets a lifted shadow side so that it reads as white.
    if (model == 0 && h.m == Shell && base.x > 0.5) diffuse = 0.36 + 0.57 * diffuse;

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
    V lit = light * (max(0.28, ssao) * floor_bounce * (1. + 0.016 * grain));
    if (maya && h.m == Shell) {
        // Dark grey inside the front slit, softly darker towards its roof, with the ribs across it.
        double open = curve(h.gap / 0.16 + .5);
        if (open > 0.) {
            double y0 = y - mx::gapDepth * curve((13. - y) / 6.);
            double low = sat((mayaSeamZ(y0) - z) / max(.2, mayaSlit(y0)));
            double v = 0.022 + 0.026 * low;
            V inside{v, v, v * 1.1};
            double fromRib = min(abs(abs(x) - mx::ribInner), abs(abs(x) - mx::ribOuter));
            double rib = curve((mx::ribHalfW - fromRib) / 0.16 + .5);
            inside = inside * (1. - rib) + base * 0.56 * rib;
            lit = lit * (1. - open) + inside * open;
        }
    }
    return lit;
}

int main(int argc, char** argv) {
    if (argc < 6) return 1;
    model = atoi(argv[1]);
    maya = model < 2;
    v2 = model == 1;
    atk = model == 2;
    op = model >= 3;
    rgb = model == 4;

    len_mm = maya ? 124.0 : atk ? 120.6 : 118.2;
    wy = maya ? mx::wheelY : len_mm * (atk ? 0.215 : 0.195);
    wr = maya ? mx::wheelR : atk ? 10.2 : 9.8;
    whw = maya ? mx::wheelHalfW : atk ? 3.70 : 3.55;
    wz = maya ? mx::wheelZ : topHeight(wy / len_mm) - wr + (atk ? 4.4 : 4.2);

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
