// Shared by every mouse: math, rasteriser, materials, lighting, and the parametric shell
// whose numbers come from a Body. Units in mm; y runs from the nose (0) to the tail.
#pragma once
#include <functional>
#include <algorithm>
#include <cmath>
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

// -----------------------------------------------------------------------------
// The numbers of one mouse. Every mouse file fills one of these; the shell is one
// implicit surface (see inside()), so these are the numbers to tune against photos.
// -----------------------------------------------------------------------------
struct Body {
    double length = 120.;
    // Framing: the y shown at the picture's centre and the width of the picture.
    double viewY = 60., viewSpan = 140.;

    // Side profile, centre line. Each side of the hump falls as drop = a*u^2 + b*u^4.
    double humpZ = 38., humpY = 65.;
    double riseA = 25., riseB = 0.;                    // towards the nose, u = 1 at the nose
    double noseRound = 0., noseRoundLen = 3.;          // extra drop that rounds the button lip
    double fallA = 20., fallB = 10., fallLen = 60.;    // towards the tail
    double (*topLine)(double y) = nullptr;             // replaces the hump formula above

    // Base: flat, rising from slantFrom to a tail edge slantZ high, within slantRun of the rear outline.
    double slantRun = 10., slantZ = 0., slantFrom = 1.e9, slantExp = 1.7;

    // Height of the widest point of the cross-section: at the nose, from bellyMidY, at the tail.
    double noseBellyZ = 10., midBellyZ = 10., tailBellyZ = 7., tailBellyY = 90., bellyMidY = 26.;
    // Section roundness above that height (2 = elliptical, higher = squarer): nose to body over
    // the first noseSquareLen, then to tail from tailSquareFrom over tailSquareLen.
    double noseSquare = 3., bodySquare = 3., tailSquare = 2.2;
    double noseSquareLen = 34., tailSquareFrom = 36., tailSquareLen = 80.;
    // How far the section's top falls towards the flanks (mm), for a domed crest over full shoulders.
    double crown = 0., crownFrom = 40., crownLen = 30.;
    // Below it: squareness (body to tail) and how far the flanks tuck in.
    double baseSquare = 7., tailBaseSquare = 4.2, baseSquareFrom = 70., baseSquareLen = 40.;
    double baseTuck = 0.15;
    // Extra half width at the desk, gone by flareZ: flanks that spread downwards.
    double flare = 0., flareZ = 20.;

    // Plan view: the flank width, a swell, a waist, and the nose and tail arcs.
    double halfW = 30.;
    double swell = 0., swellY = 85., swellLen = 16.;
    double waist = 0., waistY = 52., waistLen = 16.;
    double noseLen = 16., noseExp = 2.4, noseFull = 2., noseBlunt = 0.;
    double tailLen = 34., tailExp = 2.2, tailFull = 2.;

    // Lower nose: leans back under the lip below chinTopZ, for y < leanEndY.
    double chinTopZ = 10., chinLean = 0., chinHeel = 0., chinHeelZ = 3., leanEndY = 30.;
    double leanFade = 0.;                              // eases the lean out before leanEndY (0 = stops there)

    // Front slit under the button seam: height, where it closes, depth, inner end (|x|), ribs.
    double gapSlit = 0., gapEndY = 12., gapTaper = 4.;
    double gapDepth = 1.6, gapFadeY = 13., gapFadeLen = 6.;
    double slitInner = 4.7;
    // Lower slit towards the middle: the fraction taken off at x = 0, full height from |x| = gapCornerX.
    double gapCentreDrop = 0., gapCornerX = 24.;
    bool slitUnderLip = false;         // the lip overhangs the slit, so it fades out seen from above
    double ribInner = -99., ribOuter = -99., ribHalfW = 0.45;
    double gapTone = 1.;                               // brightness inside the slit

    // Button seam: the lip from the nose, then a shoulder parabola from (seamY0, seamZ0).
    double lipZ = 11., lipRise = 0.11;
    double seamY0 = 13., seamZ0 = 0., seamSlope = 0., seamBend = 0., seamBendAt = 20., seamBlend = 1.5;
    double (*seamLine)(double y) = nullptr;            // replaces the two lines above
    // Rear edge of the buttons at seamRearY, swept forward by seamRearSweep at |x| = seamRearHalfW
    // (0 = straight); seamCorner rounds the outer corner.
    double seamRearY = 50., seamRearSweep = 0., seamRearHalfW = 27., seamCorner = 0.8;
    double seamGrooveEndY = 58.;
    // Raised strip between the buttons; bridgeHalfW = 0: they meet at one centre line.
    double bridgeHalfW = 0., bridgeDepth = 0.;

    // Wheel, its slot, tyre and hub.
    double wheelY = 24., wheelZ = 21., wheelR = 10., wheelHalfW = 4.;
    double slotHalfW = 4.4, slotHalfL = 9.6, slotDepth = 7.;
    double tyreCrown = 0.4, hubHalfW = 3.5, hubInset = 0.05, hubDrop = 0.55;

    // Side buttons: centre y, z, half length, half height, slope, end taper, shear,
    // front-end corner radius, rear-end corner radius.
    double sideFront[9] = {44., 21., 7., 2., 0.1, 0., 0., 0.9, 0.9};
    double sideRear[9] = {61., 23., 7., 2., 0.05, 0., 0., 0.9, 0.9};
    double sideOut = 1.4, sideBevel = 0.5;
    double sideDome = .25, sideCrown = 0.;             // extra height at a button's centre / along its length
    double sideArc[2] = {0., 0.};     // how far each button bends along an arc (z drop per mm^2)
    double socketY0 = 30., socketY1 = 82.;

    // Band round the foot (bandEdge): height, climb to the tail, lift at the nose, port housing.
    double baseBand = 0.85, bandRise = 0., bandRiseFrom = 88., bandRiseExp = 1.7;
    double bandNose = 0., housingRise = 0., housingHalfW = 7.4;
};

enum Mat { Shell, Rubber, Hub, HubRing, Thumb, Cable, Strain };

struct Hit {
    float z = -500;
    V p, n;
    Mat m;
    float gap = -1;  // interpolated gap value: positive inside the front slit
};

// What the lighting needs to know about one sample.
struct Surface {
    V base = black, glow{};
    double spec = 0.045, roughness = 11.0, ao = 1.0;
    bool lift = false;  // lighter shadow side, for a white shell
};

// What one mouse file supplies.
struct Mouse {
    Body body;
    // Radius cut from the tyre at angle phi, xn = -1..1 across it.
    double (*tyreCut)(double phi, double xn);
    // Colours one sample (s holds the default for its material). Returns true when s.base is
    // already the final colour, which skips the lighting.
    bool (*shade)(const Hit& h, Surface& s);
    void (*extras)();               // extra meshes (hub rings, cable), or null
    double (*light)(const Hit& h);  // light given off at a sample, or null
};

// Global model parameters.
int model;
const Mouse* mouse;
const Body* body;
double len_mm, wy, wz, wr, whw;
#ifdef SOLID          // solid.cpp samples the surface from four threads
#define EACH_THREAD thread_local
#else
#define EACH_THREAD
#endif
EACH_THREAD V eye;
V rightV, up, center;
int W, H;
double scale;

vector<Hit> depth;

struct Vertex {
    V p, n, s;
    double gap;
};
EACH_THREAD double vertexGap;  // set by a surface function for the vertex it has just returned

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

#ifdef SOLID          // keeps each part's formula instead of drawing it
struct Part { Mat m; int nu, nv; std::function<V(double, double)> f; bool wrap; };
vector<Part> parts;
template <typename F>
void mesh(Mat m, int nu, int nv, F fun, bool wrap_u = false) { parts.push_back({m, nu, nv, fun, wrap_u}); }
#else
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
#endif

// -----------------------------------------------------------------------------
// The shared shell.
// -----------------------------------------------------------------------------
double topZ(double y) {
    const Body& b = *body;
    if (b.topLine) return b.topLine(y);
    static const Smooth smooth(.012, [](double t) {
        const Body& m = *body;
        double at = t * m.length;
        if (at <= m.humpY) {
            double u = (m.humpY - at) / m.humpY;
            return m.humpZ - m.riseA * u * u - m.riseB * u * u * u * u
                   - m.noseRound * sq(sat(1. - at / m.noseRoundLen));
        }
        double u = (at - m.humpY) / m.fallLen;
        return m.humpZ - m.fallA * u * u - m.fallB * u * u * u * u;
    });
    return smooth(y / b.length);
}

double topAt(double t) { return topZ(sat(t) * len_mm); }

double bellyZ(double y) {
    const Body& b = *body;
    return b.noseBellyZ + (b.midBellyZ - b.noseBellyZ) * curve(y / b.bellyMidY)
           + (b.tailBellyZ - b.midBellyZ) * curve((y - b.tailBellyY) / (b.length - b.tailBellyY));
}

double flankHalfW(double y) {
    const Body& b = *body;
    return b.halfW + b.swell * gauss((y - b.swellY) / b.swellLen)
           - b.waist * gauss((y - b.waistY) / b.waistLen);
}

double widthAt(double t) { return flankHalfW(sat(t) * len_mm); }

// Plan outline: the flank width closed by the nose and tail arcs.
double outline(double y) {
    const Body& b = *body;
    double e = 0., n = 1., a = 1.;
    if (y <= 0. || y >= b.length) return 0.;
    if (y < b.noseLen) {
        e = (1. - y / b.noseLen) * (1. - b.noseBlunt / b.noseLen); n = b.noseExp; a = b.noseFull;
    } else if (y > b.length - b.tailLen) {
        e = (y - (b.length - b.tailLen)) / b.tailLen; n = b.tailExp; a = b.tailFull;
    } else {
        return flankHalfW(y);
    }
    return flankHalfW(y) * pow(max(0., 1. - pow(e, n)), 1. / a);
}

// Height of the underside at (x, y).
double baseZ(double x, double y) {
    const Body& b = *body;
    if (y <= b.slantFrom) return 0.;
    double rise = pow(sat((y - b.slantFrom) / (b.length - b.slantFrom)), b.slantExp);
    double f = pow(abs(x) / flankHalfW(y), b.tailFull);
    double rearY = b.length - b.tailLen + b.tailLen * pow(max(0., 1. - f), 1. / b.tailExp);
    return b.slantZ * rise * sq(sat(1. - (rearY - y) / b.slantRun));
}

double seamZ(double y) {
    const Body& b = *body;
    y = max(0., y);
    if (b.seamLine) return b.seamLine(y);
    double lip = b.lipZ + b.lipRise * y;
    double d = y - b.seamY0;
    double shoulder = b.seamZ0 + b.seamSlope * d + b.seamBend * d * (d - b.seamBendAt);
    return smax(lip, shoulder, b.seamBlend);
}

// How far the lower nose sits back at height z, with no corner where it starts.
double chinBack(double z) {
    const Body& b = *body;
    constexpr double ease = 3.;
    double s = max(0., b.chinTopZ + .5 * ease - z);
    s = s < ease ? s * s / (2. * ease) : s - .5 * ease;
    return b.chinLean * s + b.chinHeel * sq(sat((b.chinHeelZ - z) / b.chinHeelZ));
}

// The whole shell: x/outline and height T (0 = widest, 1 = crest or base),
// joined as (x/W)^m + T^m <= 1.
bool inside(V p) {
    const Body& b = *body;
    if (p.z < baseZ(p.x, p.y)) return false;  // flat plate, rising under the tail
    double lean = p.y < b.leanEndY ? chinBack(p.z) : 0.;
    if (b.leanFade > 0.) lean *= curve((b.leanEndY - p.y) / b.leanFade);
    double w = outline(p.y - lean);
    if (w <= 0.) return false;
    w += b.flare * sq(sat(1. - p.z / b.flareZ));
    double zs = bellyZ(p.y), t, m;
    if (p.z > zs) {
        t = (p.z - zs) / max(.02, topZ(p.y) - (b.crown > 0. ? b.crown * curve((p.y - b.crownFrom) / b.crownLen) * sat((topZ(p.y) - zs) / 20.) * sq(min(1., abs(p.x) / w)) : 0.) - zs);
        m = mix_d(b.noseSquare, b.bodySquare, curve(p.y / b.noseSquareLen));
        m = mix_d(m, b.tailSquare, curve((p.y - b.tailSquareFrom) / b.tailSquareLen));
    } else {
        t = (zs - p.z) / (zs * (1. + b.baseTuck));
        m = mix_d(b.baseSquare, b.tailBaseSquare, curve((p.y - b.baseSquareFrom) / b.baseSquareLen));
    }
    return pow(abs(p.x) / w, m) + pow(t, m) <= 1.;
}

// Signed distance to the outline of the nearer button on the upper shell: negative on the
// button, 0 on the one line made of the centre split, rear edge, side seam and front lip.
double buttonSDF(double x, double y, double z) {
    const Body& b = *body;
    double X = abs(x);
    double d_lip = seamZ(y) - z;
    double d_rear = y - (b.seamRearY - b.seamRearSweep * sq(x / b.seamRearHalfW));
    double d_inner = b.bridgeHalfW * curve((wy + 4. - y) / 2.) - X;
    return smax(smax(d_rear, d_lip, b.seamCorner), d_inner, 0.8);
}

double slotSDF(double x, double y) {
    return rbox(x, y - wy, body->slotHalfW, body->slotHalfL, 2.2);
}

// Side button outline in (y, z); negative inside.
double sideSDF(int k, double y, double z) {
    const double* s = k == 0 ? body->sideFront : body->sideRear;
    double u = y - s[0], v = z - s[1] - u * s[4] + body->sideArc[k] * u * u;
    u -= s[6] * v;
    return rbox(u, v, s[2] + s[5] * v, s[3], u < 0. ? s[7] : s[8]);
}

double sideSocket(double y, double z) {
    double d = min(sideSDF(0, y, z), sideSDF(1, y, z));
    return 0.7 * curve((0.55 - d) / 0.45);
}

// Height of the front slit at y.
double slitHeight(double y) {
    return body->gapSlit * curve((body->gapEndY - y) / body->gapTaper);
}

// Positive inside the narrow slit under the button seam.
double slitSDF(double x, double y, double z) {
    double slit = slitHeight(y) * (1. - body->gapCentreDrop * (1. - curve(abs(x) / body->gapCornerX)));
    double seam = seamZ(y);
    if (slit <= 0.) return -1.;
    return min({z - (seam - slit), seam - z, (abs(x) - body->slitInner - .3) * .8}) - max(0., .1 - .2 * slit);
}

// Shell surface: rays cast from a spine inside the body (hemisphere fans at both ends),
// then the seam groove, wheel well and centre strip pressed in.
V shellCore(double u, double v) {
    const Body& b = *body;
    constexpr double front = .34, rear = .26, y0 = 20.;
    const double y1 = b.length - b.tailLen;
    double th = (u - .5) * 2. * pi, beta = .5 * pi, y = y0;
    if (v < front) beta *= v / front;
    else if (v > 1. - rear) { beta *= 1. + (v - (1. - rear)) / rear; y = y1; }
    else y = y0 + (y1 - y0) * (v - front) / (1. - front - rear);
    double sb = (v <= 0. || v >= 1.) ? 0. : sin(beta);
    // The spine ends level with the tail tip so the mesh pole sits on that edge.
    V o{0., y, mix_d(bellyZ(y), b.tailBellyZ, curve((y - 45.) / (y1 - 45.)))};
    V dir{u == 0. || u == 1. || abs(u - .5) < 1.e-9 ? 0. : sb * sin(th), -cos(beta), sb * cos(th)};
    double lo = 0., hi = 140.;
    for (int i = 0; i < 32; i++) {
        double mid = .5 * (lo + hi);
        (inside(o + dir * mid) ? lo : hi) = mid;
    }
    V p = o + dir * lo;
    double X = abs(p.x);

    if (p.y < b.seamGrooveEndY && p.z > seamZ(p.y) - 2.) {
        double seam = abs(buttonSDF(p.x, p.y, p.z));
        if (seam < 1.6 && slotSDF(p.x, p.y) > .8)
            p = o + dir * (lo - 0.3 * gauss(seam / 0.42));
    }

    double top = curve((p.z - bellyZ(p.y) - 0.6) / 1.5);
    if (top > 0.) {
        double drop = 0.;
        double slot_d = slotSDF(p.x, p.y);
        if (slot_d < 1.0) drop += b.slotDepth * curve((1.0 - slot_d) / 1.45);
        drop += b.bridgeDepth * curve((b.bridgeHalfW + .25 - X) / .6) * curve((wy + .5 - p.y) / 4.8)
                * curve((p.y - 1.) / 9.);
        p.z -= drop * top;
    }

    // Slit under each button lip: pressed back, and painted dark from the unpressed position.
    double g = p.y < b.gapEndY ? slitSDF(p.x, p.y, p.z) : -1.;
    vertexGap = max(-1., g);
    if (g > 0.) p.y += b.gapDepth * curve(g / 0.5) * curve((b.gapFadeY - p.y) / b.gapFadeLen);
    return p;
}

V shell(double u, double v) {
    V p = shellCore(u, v);
    if (p.x < -12. && p.y > body->socketY0 && p.y < body->socketY1) p.x += sideSocket(p.y, p.z);
    return p;
}

double leftFlankX(double y, double z) {
    double lo = 0., hi = 40.;
    for (int i = 0; i < 30; i++) {
        double mid = .5 * (lo + hi);
        (inside({mid, y, z}) ? lo : hi) = mid;
    }
    return -lo;
}

// Side buttons: rounded pads following sideSDF, standing off the flank.
void addSideButton(int k) {
    const double* s = k == 0 ? body->sideFront : body->sideRear;
    mesh(Thumb, 160, 36, [=](double u, double v) {
        double ang = u * 2. * pi, dy = cos(ang), dz = sin(ang) * .6;
        double lo = 0., hi = 14.;
        for (int it = 0; it < 24; it++) {
            double mid = .5 * (lo + hi);
            double z = s[1] + dz * mid + dy * mid * s[4] - body->sideArc[k] * sq(dy * mid);
            (sideSDF(k, s[0] + dy * mid, z) < 0. ? lo : hi) = mid;
        }
        double frac, off;
        if (v < .6) {
            frac = v / .6 * .82;
            off = body->sideOut + body->sideDome * (1. - sq(v / .6));
        } else if (v < .85) {
            double a = (v - .6) / .25 * .5 * pi;
            frac = .82 + .18 * sin(a);
            off = body->sideOut - body->sideBevel * (1. - cos(a));
        } else {
            double f = (v - .85) / .15;
            frac = 1.;
            off = (body->sideOut - body->sideBevel) * (1. - f) - 1.2 * f;
        }
        off += body->sideCrown * (1. - sq(dz * lo * frac / s[3]));
        frac = max(frac, 1.e-3);  // keeps a usable normal at the centre
        double ly = dy * lo * frac;
        double y = s[0] + ly, z = s[1] + dz * lo * frac + ly * s[4] - body->sideArc[k] * ly * ly;
        double sx = leftFlankX(y, z), e = .4;
        double nx_y = -(leftFlankX(y + e, z) - leftFlankX(y - e, z)) / (2. * e);
        double nx_z = -(leftFlankX(y, z + e) - leftFlankX(y, z - e)) / (2. * e);
        return V{sx, y, z} + V{-1., -nx_y, -nx_z}.norm() * off;
    }, true);
}

void modelMouse() {
    mesh(Shell, 720, 760, shell, true);

    double wheel_y = wy;

    mesh(Rubber, 48, 320, [=](double u, double v) {
        double a = (u - 0.5) * pi;
        double phi = v * 2. * pi;
        double xn = sin(a);
        double r = wr - body->tyreCrown * pow(abs(xn), 2.4);
        r -= mouse->tyreCut(phi, xn);
        return V{xn * whw, wheel_y + r * sin(phi), wz + r * cos(phi)};
    }, true);

    mesh(Hub, 20, 96, [=](double u, double v) {
        double phi = v * 2. * pi;
        double b = u * pi;
        double core_r = wr - body->hubDrop;
        return V{(body->hubHalfW - body->hubInset) * power(cos(b), 0.22),
                 wheel_y + core_r * power(sin(b), 0.22) * sin(phi),
                 wz + core_r * power(sin(b), 0.22) * cos(phi)};
    }, true);

    for (int k = 0; k < 2; k++) addSideButton(k);
    if (mouse->extras) mouse->extras();
}

// Distance in from the edge of the flat plate (the lower nose sits back from the outline).
double plateEdge(double x, double y) {
    double back = y < body->leanEndY ? chinBack(0.) : 0.;
    return outline(y - back) * .94 - abs(x);
}

// Top of the band round the foot; at the front it can rise into a port housing.
double bandEdge(double x, double y) {
    const Body& b = *body;
    double X = abs(x);
    double floorZ = baseZ(x, y);
    // Under the tail the band ends on the slant's own edge, so the tip reads as one line.
    double rise = pow(sat((y - b.bandRiseFrom) / (b.length - b.bandRiseFrom)), b.bandRiseExp);
    return max(b.baseBand + b.bandRise * rise + b.bandNose * curve((16. - y) / 14.)
               + (y < 14. ? b.housingRise * curve((b.housingHalfW - X) / 2.2) : 0.), floorZ + 0.3);
}

// -----------------------------------------------------------------------------
// Shading shared by the mice' own shade functions.
// -----------------------------------------------------------------------------
// The wheel slot and the shadow round it.
void shadeSlot(const Hit& h, Surface& s) {
    double y = h.p.y, z = h.p.z;
    double height = topAt(y / len_mm);
    double slot_d = slotSDF(h.p.x, y);
    if (z > height * 0.45 && slot_d < 0.0) {
        s.base = V{0.007, 0.007, 0.009};
        s.spec = 0.01;
        s.ao *= 0.24;
    } else if (z > height * 0.45 && slot_d < 1.5) {
        s.ao *= 0.54 + 0.46 * curve(slot_d / 1.5);
    }
}

// The line round the buttons: half width, colour, strength and width of its shadow.
void shadeSeam(const Hit& h, Surface& s, double half_w, V ink_col, double shadow, double shadowW) {
    double x = h.p.x, y = h.p.y, z = h.p.z;
    if (y >= body->seamRearY + 2. || z <= seamZ(y) - 2.0) return;
    double seam = abs(buttonSDF(x, y, z));
    if (slotSDF(x, y) < 0.9) half_w = -1.;  // the split stops at the wheel slot
    if (seam < half_w + 0.9) {
        double ink = curve((half_w - seam) / 0.16);
        s.base = s.base * (1. - ink) + ink_col * ink;
        s.spec = s.spec * (1. - ink) + 0.008 * ink;
        if (half_w > 0.) s.ao *= 1. - shadow * gauss(seam / shadowW);
    }
}

// Shadow in the hollows the side buttons sit in.
void shadeSockets(const Hit& h, Surface& s) {
    if (h.p.x < -12.0 && h.p.y > body->socketY0 && h.p.y < body->socketY1)
        s.ao *= 1. - 0.45 * sideSocket(h.p.y, h.p.z);
}

// The colour of one sample, in linear light.
V shade(Hit h, int ix, int iy) {
    double x = h.p.x, y = h.p.y, z = h.p.z;
    V n = h.n;
    Surface s;

    if (h.m == Rubber) {
        s.base = V{0.016, 0.016, 0.019};
        s.spec = 0.06;
        s.roughness = 16.0;
    } else if (h.m == Hub) {
        s.base = V{0.022, 0.023, 0.028};
        s.spec = 0.04;
    } else if (h.m == Thumb) {
        s.base = V{0.015, 0.016, 0.019};
        s.spec = 0.095;
        s.roughness = 20.;
    } else if (h.m == Cable || h.m == Strain) {
        s.base = V{0.014, 0.014, 0.017};
        s.spec = h.m == Strain ? 0.045 : 0.025;
        s.roughness = 12.;
    }
    if (mouse->shade(h, s)) return s.base;
    if (h.m == Rubber) s.ao *= 0.42 + 0.58 * curve((z - topAt(wy / len_mm) + 1.5) / 5.0);

    V base = s.base;
    V key = V{-0.58, -0.45, 0.90}.norm();
    V fill = V{0.72, 0.22, 0.66}.norm();
    V rim = V{0.15, 0.85, 0.50}.norm();
    double diffuse = 0.24 + 0.48 * sat(n.dot(key)) + 0.24 * sat(n.dot(fill)) + 0.12 * sat(n.dot(rim)) + 0.06 * sat(n.z);
    // A white shell gets a lifted shadow side so that it reads as white.
    if (s.lift && h.m == Shell && base.x > 0.5) diffuse = 0.36 + 0.57 * diffuse;

    V refl = n * (2. * n.dot(eye)) - eye;
    double shine = 0.90 * pow(sat(refl.dot(V{-0.48, -0.58, 0.66}.norm())), s.roughness)
                 + 0.75 * pow(sat(refl.dot(V{0.58, 0.36, 0.73}.norm())), s.roughness * 1.25)
                 + 0.38 * pow(sat(refl.dot(V{0.10, 0.82, 0.56}.norm())), s.roughness * 1.4);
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

    V lamp = (base * diffuse + V{0.95, 0.96, 1.0} * (s.spec * shine + (0.055 + 0.05 * sat(n.z)) * fresnel)) * s.ao + s.glow;
    double grain = (((ix * 2654435761u) ^ (iy * 40503u + iy * 261983u)) % 10001) * 0.0001 - 0.5;
    double floor_bounce = 0.88 + 0.12 * curve(z / 8.0);
    V lit = lamp * (max(0.28, ssao) * floor_bounce * (1. + 0.016 * grain));
    if (h.m == Shell && body->gapSlit > 0.) {
        // Dark grey inside the front slit, softly darker towards its roof, with the ribs across it.
        double open = curve(h.gap / 0.16 + .5);
        if (body->slitUnderLip) open *= 1. - curve((eye.z - .25) / .5);
        if (open > 0.) {
            double y0 = y - body->gapDepth * curve((body->gapFadeY - y) / body->gapFadeLen);
            double low = sat((seamZ(y0) - z) / max(.2, slitHeight(y0)));
            double v = (0.022 + 0.026 * low) * body->gapTone;
            V in{v, v, v * 1.1};
            double fromRib = min(abs(abs(x) - body->ribInner), abs(abs(x) - body->ribOuter));
            double rib = curve((body->ribHalfW - fromRib) / 0.16 + .5);
            in = in * (1. - rib) + base * 0.56 * rib;
            lit = lit * (1. - open) + in * open;
        }
    }
    return lit;
}
