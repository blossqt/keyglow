// LAMZU Maya X (model 0) and Maya X V2 (model 1).
#pragma once
#include "body.h"

namespace mx {
// Side wordmark (left edge, bottom, width of one unit, letter height) and light slit.
constexpr double logoY = 16.2, logoZ = 8.0, logoUnit = 3.1, logoSize = 3.0;
constexpr double slitY = 22.5, slitZ = 5.3, slitHalf = 2.7;
// Wheel tread: one wave running round the tyre with curled ends.
constexpr double treadPitch = 5.6, treadSwing = 2.8, treadCurl = -0.65, treadSlant = 0.45;
// Purple Shadow (V2): sRGB colour along the length, bright at the nose, black from the hump back.
struct Stop { double y, r, g, b; };
constexpr Stop fade[] = {{10., 214, 143, 248}, {18., 203, 133, 236}, {27., 152, 104, 178},
                         {35., 110, 86, 120},  {44., 84, 69, 91},    {52., 57, 49, 61},
                         {62., 31, 29, 34},    {85., 14, 13, 16}};
}  // namespace mx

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
    s -= mx::treadSlant * x;
    s -= mx::treadPitch * floor(s / mx::treadPitch + .5);
    double best = 1.e9;
    for (const V& q : wave) best = min(best, sq(x - q.x) + sq(s - q.y));
    return sqrt(best);
}

// Purple Shadow's shell colour at y, linear.
V mayaFade(double y) {
    const mx::Stop* a = mx::fade;
    const mx::Stop* last = a + sizeof(mx::fade) / sizeof(mx::Stop) - 1;
    while (a + 1 < last && y > a[1].y) a++;
    double f = sat((y - a[0].y) / (a[1].y - a[0].y));
    auto lin = [f](double p, double q) { return pow(mix_d(p, q, f) / 255., 2.2); };
    return {lin(a[0].r, a[1].r), lin(a[0].g, a[1].g), lin(a[0].b, a[1].b)};
}

// Maya underside (x, y from the nose): feet, sensor ring, wheel window, USB block, controls,
// struts and the honeycomb. Colours are final.
V shadeMayaBase(double x, double y) {
    double X = abs(x);
    const V pad{0.78, 0.79, 0.81}, padRim{0.58, 0.59, 0.61}, frame{0.014, 0.0145, 0.016},
        lip{0.052, 0.055, 0.060}, floorCol{0.022, 0.023, 0.026}, hole{0.0025, 0.0025, 0.003};
    double edge = plateEdge(x, y);
    if (edge < 1.2) return V{0.018, 0.019, 0.022};  // the rim, also seen from the side
    auto foot = [&](double d) { return d < -0.55 ? pad : padRim; };
    // Front feet follow the front corners and end on a slant; the gap between them is the notch.
    double front = smax(smax(1.3 - edge, 8.3 - X, 3.), smax(8. - y, (y - 17. - 0.75 * (X - 8.3)) * .8, 3.), 3.);
    if (front < 0.) return foot(front);
    // One rear crescent: a smooth dip inside, the tail's curve outside.
    double inner = 89. + 18.5 * exp(-pow(X / 15.5, 2.4));
    double outer = 89. + 28. * sqrt(max(0., 1. - pow(min(1., X / 28.6), 2.6)));
    double rear = smax(smax((inner - y) * .75, (y - outer) * .8, 4.), smax(X - 27.8, 1.2 - edge, 2.), 2.);
    if (rear < 0.) return foot(rear);
    // Two round feet in raised dark rings.
    double dot = hypot(X - 18.7, y - 57.7);
    if (dot < 4.6) return foot(dot - 4.6);
    if (dot < 6.6) return dot > 6.0 ? lip : frame;
    // Sensor ring round the lens.
    double ring = rbox(x, y - 57.6, 8.6, 9.7, 6.2), well = rbox(x, y - 57.7, 4.5, 6.5, 4.4);
    if (ring < 0. && well > 0.) return foot(max(ring, -well));
    if (well <= 0.) {
        if (rbox(x, y - 57.7, 2.3, 4.2, 2.2) < 0.)
            return rbox(x, y - 56., 0.8, 1.2, 0.8) < 0. ? V{0.42, 0.45, 0.50} : V{0.09, 0.10, 0.12};
        return hole;
    }
    if (ring < 1.7) return ring > 1.1 ? lip : frame;
    // DPI button on its tab, and the power switch.
    double dpi = hypot(x, y - 42.8);
    if (dpi < 1.8) return lip;
    if (dpi < 2.5) return hole;
    if (dpi < 4.2 || rbox(x, y - 45.5, 4.2, 3., 1.) < 0.) return frame;
    double block = rbox(x, y - 72.2, 5.5, 3.3, 1.);
    if (block < 0.) {
        if (rbox(x + 1.9, y - 72.2, 0.8, 0.9, 0.2) < 0.) return V{0.12, 0.12, 0.13};
        if (rbox(x, y - 72.2, 2.9, 1.2, 0.3) < 0.) return hole;
        return block > -0.6 ? lip : frame;
    }
    // Wheel window with the tyre in it.
    double window = rbox(x, y - 26., 5.5, 10.6, 2.);
    if (window < 0.) {
        double along = (y - wy) / wr;
        if (X < 4.3 && abs(along) < 1.) {
            double s = asin(along) * wr;
            double shadeOf = 0.35 + 0.65 * sqrt(1. - along * along) * (1. - 0.5 * sq(x / 4.3));
            double groove = gauss(mayaTread(s, x) / 0.34);
            return V{0.045, 0.045, 0.050} * (shadeOf * (1. - 0.8 * groove));
        }
        return hole;
    }
    if (window < 1.2) return window < 0.5 ? lip : frame;
    // USB block between the front feet, with the white connector.
    double usb = rbox(x, y - 10.5, 6.2, 5.2, 0.8);
    if (usb < 0.) {
        if (rbox(x, y - 9.8, 4.0, 2.8, 0.4) < 0.)
            return rbox(abs(x) - 1.7, y - 8.6, 0.5, 1.3, 0.2) < 0. ? V{0.20, 0.21, 0.22} : pad * 0.8;
        if (abs(y - 14.) < 0.35 || abs(x) < 0.35) return lip;
        return usb > -0.6 ? lip : hole;
    }
    // Honeycomb with thin gold lines, ending on the crescent's curve.
    double comb = max({X - (9.7 - 1.2 * sq(sat((y - 88.) / 18.))), 75.3 - y, y - (inner - 1.0)});
    if (comb < 0.) {
        const double p = 4.2, q = p * sqrt(3.);     // flat-topped cells, columns 3.64 apart
        double u = y - 75.3, v = x;
        double au = remainder(u, p), av = remainder(v, q);
        double bu = remainder(u - p / 2, p), bv = remainder(v - q / 2, q);
        if (au * au + av * av > bu * bu + bv * bv) { au = bu; av = bv; }
        double hex = max(abs(au), abs(au) * .5 + abs(av) * .866);
        return hex > 1.84 ? V{0.74, 0.66, 0.46} : hex > 1.55 ? V{0.035, 0.028, 0.014} : V{0.006, 0.005, 0.005};
    }
    if (comb < 0.9) return frame;
    // Two struts to each side of the round feet; the outer pair borders the solid middle.
    double wide = min(seg2d(X, y, 12.3, 53., 22.4, 25.5), seg2d(X, y, 11.6, 62.5, 23., 87.)) - 1.1;
    double thin = min(seg2d(X, y, 14.2, 53., 26.4, 36.4), seg2d(X, y, 13., 62.5, 27.2, 75.4)) - 0.8;
    double strut = min(wide, thin);
    if (strut < 0.) return strut > -0.3 ? lip : frame;
    double rail = min(edge - 2.6, 26.6 - X);
    if (rail < 0.) return rail > -0.5 ? lip : frame;
    // Openings: outside the front struts, and everything behind the sensor beside the honeycomb.
    double ahead = smax(27. - y, y - 57.7, 1.5), behind = smax(smax(57.7 - y, y - 87., 1.5), 9.9 - X, 1.5);
    if (behind < 0. || (ahead < 0. && X > 22.4 - (y - 25.5) * 0.367)) return hole;
    return floorCol;
}

double mayaTyreCut(double phi, double xn) {
    return 0.34 * gauss(mayaTread(phi * wr, xn * whw) / 0.3) + 0.14 * gauss((abs(xn) - 0.90) / 0.045);
}

bool mayaShade(const Hit& h, Surface& s) {
    bool v2 = model == 1;
    double x = h.p.x, y = h.p.y, z = h.p.z, X = abs(x);
    V n = h.n;
    V& base = s.base;
    if (h.m == Rubber) {
        double phi = atan2(y - wy, z - wz);
        s.ao *= 1. - 0.6 * gauss(mayaTread(phi * wr, x) / 0.34);
        s.spec = 0.09;
        s.roughness = 22.0;
    } else if (h.m == Thumb) {
        s.spec = 0.11;
    }
    if (h.m != Shell) return false;

    base = v2 ? mayaFade(y) : V{0.93, 0.935, 0.945};
    if (v2) {
        s.spec = 0.022;
        s.roughness = 7.0;
    }
    s.lift = !v2;

    double slot_d = slotSDF(x, y);
    if (y > wy && z > topAt(y / len_mm) * 0.45 && slot_d < 1.2) {
        // The rear wall of the wheel well stays in shadow.
        double lit = 1. - (1. - curve(slot_d / 1.2)) * curve((y - wy) / 6.);
        base = base * lit + V{0.007, 0.007, 0.009} * (1. - lit);
        s.ao *= 0.3 + 0.7 * lit;
    }
    shadeSlot(h, s);
    shadeSeam(h, s, v2 ? 0.26 : 0.2, v2 ? base * 0.12 : V{0.20, 0.21, 0.23}, v2 ? 0.3 : 0.16, 0.36);
    // Subtle nose center bridge.
    if (y < wy - 8.5 && X < 5.5 && z >= seamZ(y)) {
        double ch = curve((5.2 - X) / 1.5) * curve((wy - 8.0 - y) / 3.0);
        base = base * (1. - 0.06 * ch);
    }

    // Band round the foot: dark on the white shell, black on the V2 with a deep purple housing.
    // At the front it rises into the USB-C housing, up to the level of the slit.
    double band = curve((bandEdge(x, y) - z) / 0.25 + .5);
    V col = v2 ? V{0.004, 0.0035, 0.0045} : V{0.022, 0.023, 0.027};
    if (v2 && y < 14.) col = col + (V{0.085, 0.018, 0.17} - col) * curve((body->housingHalfW - X) / 2.2);
    base = base * (1. - band) + col * band;
    s.spec = s.spec * (1. - band) + 0.025 * band;

    // Front USB-C port recess.
    if (y < 7.5) {
        double ud = rbox(x, z - 6.2, 4.5, 1.7, 1.4);
        if (ud >= 0. && ud < .5) {
            base = V{0.34, 0.35, 0.38};
        } else if (ud < 0.) {
            base = V{0.005, 0.005, 0.007};
            s.spec = 0.006;
        }
    }

    // LAMZU side wordmark and cyan indicator slit.
    if (x < 0 && y > mx::logoY - 1. && y < mx::logoY + 17. && z > mx::slitZ - 1.6 && z < mx::logoZ + 4.5) {
        if (rbox(y - mx::slitY, z - mx::slitZ, mx::slitHalf, 0.48, 0.45) < 0.) {
            base = V{0.16, 0.80, 0.98};
            return true;
        }
        double u_logo = (y - mx::logoY) / mx::logoUnit;
        double v_logo = (z - mx::logoZ) / mx::logoSize;
        if (u_logo >= -0.1 && u_logo <= 5.25 && v_logo >= -0.1 && v_logo <= 1.1) {
            double ld = lamzuLogoDist(u_logo, v_logo);
            double ink = curve((0.11 - ld) / 0.05);
            if (ink > 0.) {
                // Maya X fades bronze to black along the word; V2 is a pale gold.
                double along = curve((u_logo - 1.6) / 3.4);
                V mark = v2 ? V{0.80, 0.72, 0.52}
                            : V{0.62, 0.34, 0.05} * (1. - along) + V{0.05, 0.035, 0.02} * along;
                base = base * (1. - ink) + mark * ink;
            }
        }
    }

    shadeSockets(h, s);

    // From well below, the start of the tail's slant belongs to the underside too.
    bool onPlate = z < 0.04 || (z < 0.5 && plateEdge(x, y) < 1.) || (eye.z < -0.2 && z < 0.6 && y > 80.);
    if ((!v2 || eye.z < -0.01) && n.z < -0.55 && onPlate) {
        base = shadeMayaBase(x, y) * (0.86 + 0.14 * gauss(x / 22.));
        return true;
    }
    return false;
}

Body mayaBody() {
    Body b;
    b.length = 124.0;
    b.viewY = 62.0;
    b.humpZ = 40.0;
    b.humpY = 62.0;
    b.riseA = 37.9;
    b.riseB = -12.4;
    b.noseRound = 2.2;
    b.noseRoundLen = 3.0;
    b.fallA = 18.1;
    b.fallB = 11.9;
    b.fallLen = 60.0;
    b.slantRun = 11.5;
    b.slantZ = 7.2;
    b.slantFrom = 90.0;
    b.slantExp = 1.7;
    b.noseBellyZ = 11.8;
    b.midBellyZ = 11.0;
    b.tailBellyZ = 7.3;
    b.tailBellyY = 90.0;
    b.noseSquare = 3.3;
    b.bodySquare = 3.6;
    b.tailSquare = 2.2;
    b.baseSquare = 7.0;
    b.tailBaseSquare = 4.2;
    b.baseTuck = 0.15;
    b.halfW = 31.0;
    b.swell = 1.15;
    b.swellY = 91.0;
    b.swellLen = 14.0;
    b.noseLen = 18.2;
    b.noseExp = 2.45;
    b.noseFull = 1.2;
    b.noseBlunt = 0.55;
    b.tailLen = 42.0;
    b.tailExp = 2.5;
    b.tailFull = 2.0;
    b.chinTopZ = 10.2;
    b.chinLean = 0.50;
    b.chinHeel = 2.6;
    b.chinHeelZ = 3.6;
    b.gapSlit = 1.4;
    b.gapEndY = 12.0;
    b.gapTaper = 4.0;
    b.gapDepth = 1.6;
    b.ribInner = 12.5;
    b.ribOuter = 20.5;
    b.ribHalfW = 0.45;
    b.lipZ = 11.5;
    b.lipRise = 0.31;
    b.seamY0 = 13.0;
    b.seamZ0 = 17.3;
    b.seamSlope = 0.435;
    b.seamBend = -0.00446;
    b.seamRearY = 58.0;
    b.seamRearSweep = 7.0;
    b.seamRearHalfW = 27.0;
    b.seamCorner = 0.8;
    b.bridgeHalfW = 4.7;
    b.bridgeDepth = 0.9;
    b.wheelY = 23.6;
    b.wheelZ = 20.9;
    b.wheelR = 10.3;
    b.wheelHalfW = 4.5;
    b.slotHalfW = 4.8;
    b.slotHalfL = 10.0;
    {
        const double values[9] = {46.8, 22.4, 8.8, 2.9, 0.23, 0.34, 0.0, 2.8, 0.85};
        copy(values, values + 9, b.sideFront);
    }
    {
        const double values[9] = {67.1, 24.8, 8.5, 3.1, -0.01, 0.0, 0.26, 0.85, 2.8};
        copy(values, values + 9, b.sideRear);
    }
    b.sideOut = 1.5;
    b.sideBevel = 0.8;
    b.baseBand = 2.8;
    b.bandRise = 4.3;
    b.bandRiseFrom = 88.0;
    b.bandRiseExp = 1.7;
    b.slitInner = b.bridgeHalfW;
    b.leanEndY = 30.;
    b.bellyMidY = 26.;
    b.noseSquareLen = 34.;
    b.tailSquareFrom = 36.;
    b.tailSquareLen = 80.;
    b.baseSquareFrom = 70.;
    b.baseSquareLen = 40.;
    b.gapFadeY = 13.;
    b.gapFadeLen = 6.;
    b.seamGrooveEndY = 66.;
    b.slotDepth = 7.0;
    b.tyreCrown = 0.82;
    b.hubHalfW = 4.10;
    b.hubInset = 0.05;
    b.hubDrop = 0.80;
    b.bandNose = 0.8;
    b.housingRise = 7.3;
    b.housingHalfW = 7.4;
    return b;
}

const Mouse mayaMouse{mayaBody(), mayaTyreCut, mayaShade, nullptr, nullptr};
