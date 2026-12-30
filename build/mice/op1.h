// Endgame Gear OP1 8K (model 3) and OP1 RGB (model 4): one shell. Published size 118.2 x 60.5 x 37.2 mm.
#pragma once
#include "body.h"

namespace op {
// Side profile: nose lip, hump and tail edge.
constexpr double peak = 37.1, peakAt = 0.615, noseTop = 13.1, tailTop = 8.5;
constexpr double riseExp = 1.015, fallExp = 2.08, fallRound = 0.94;
// Emblem on the left flank (back edge, bottom, mm per unit).
constexpr double logoY = 12.6, logoZ = 4.4, logoW = 1.28, logoH = 1.26;
// The RGB shell's triangle lattice (row height, half width, extent) and its light.
constexpr double latticeRow = 6.8, latticeHalfW = 18.5, latticeY0 = 49., latticeY1 = 121.;
constexpr double lightY = 88.;
}  // namespace op

// Endgame Gear's emblem, in its own units: a slanted bar over a squared hook. Negative inside.
double eggLogoDist(double u, double v) {
    u -= .26 * v;
    // A box with its upper-left and lower-right corners rounded.
    auto plate = [&](double v0, double v1) {
        double cu = u - 2.75, cv = v - (v0 + v1) / 2;
        return rbox(cu, cv, 2.75, (v1 - v0) / 2, cu * cv < 0. ? min(1.0, (v1 - v0) * .45) : .04);
    };
    double gap = min(rbox(u - 2.76, v - 1.41, 1.50, .30, .2), rbox(u - 3.93, v - 2.3, .33, 1.19, .2));
    return min(plate(3.45, 4.6), max(plate(0., 2.85), -gap));
}

double op1Top(double y) {
    static const Smooth smooth(.012, [](double t) {
        using namespace op;
        if (t <= peakAt) return -2.2 * sq(sat(1. - t / .03)) + noseTop + (peak - noseTop) * sin(0.5 * pi * pow(sat(t / peakAt), riseExp));
        double u = sat((t - peakAt) / (1. - peakAt));
        return tailTop + (peak - tailTop) * pow(max(0., 1. - pow(u, fallExp)), fallRound);
    });
    return smooth(y / body->length);
}

double op1TyreCut(double phi, double) {
    return 0.28 * (1. - curve((cos(phi * 36.) + 0.20) / 0.40));
}

// Cable and its chunky segmented strain relief, rising from the nose. s runs forward from the nose.
double op1CableZ(double s) {
    double a = max(0., s - 1.5);
    return 4.4 + 0.56 * a - 0.0045 * a * a;
}

void op1Extras() {
    mesh(Strain, 40, 200, [](double u, double v) {
        double a = u * 2. * pi;
        double s = -5. + 21. * v;
        // Square-cut rings with deep notches, narrowing a little towards the cable.
        double r = 3.15 - 0.55 * sat(s / 16.);
        double notch = 0.;
        for (double at : {4.6, 8.6, 12.4}) notch = max(notch, curve((1.05 - abs(s - at)) / .35));
        r -= 1.05 * notch * (0.6 + 0.4 * curve((abs(cos(a)) - 0.25) / 0.3));
        r = mix_d(r, 1.9, (s - 15.4) / .6);
        double cx = power(cos(a), 0.7), cz = power(sin(a), 0.7);
        return V{r * cx, -s, op1CableZ(s) + r * cz * 0.92};
    }, true);

    mesh(Cable, 24, 120, [](double u, double v) {
        double a = u * 2. * pi;
        double s = 15.5 + 18. * v;
        double r = (1.82 + 0.05 * cos(s * 9. + 8. * a) * cos(s * 9. - 8. * a)) * curve((34. - s) / .6);
        return V{r * cos(a), -s, op1CableZ(s) + r * sin(a)};
    }, true);
}

// One capital of the underside lettering on a 1 x 2 grid.
double op1Letter(char c, double u, double v) {
    double d = 99.;
    auto line = [&](int ax, int ay, int bx, int by) {
        d = min(d, seg2d(u, v, ax * .5, ay * .5, bx * .5, by * .5));
    };
    auto left = [&] { line(0, 0, 0, 4); };
    auto top = [&] { line(0, 4, 2, 4); };
    auto middle = [&] { line(0, 2, 2, 2); };
    auto bottom = [&] { line(0, 0, 2, 0); };
    switch (c) {
    case 'E': left(), top(), middle(), bottom(); break;
    case 'N': left(), line(2, 0, 2, 4), line(0, 4, 2, 0); break;
    case 'D': left(), line(0, 4, 1, 4), line(1, 4, 2, 3), line(2, 3, 2, 1), line(2, 1, 1, 0), line(0, 0, 1, 0); break;
    case 'G': left(), top(), bottom(), line(2, 0, 2, 2), line(1, 2, 2, 2); break;
    case 'A': left(), top(), middle(), line(2, 0, 2, 4); break;
    case 'M': left(), line(2, 0, 2, 4), line(0, 4, 1, 2), line(1, 2, 2, 4); break;
    case 'R': left(), top(), middle(), line(2, 2, 2, 4), line(1, 2, 2, 0); break;
    }
    return d;
}

// Lettering on the underside: u runs along the word, v up it, both in mm.
double op1Text(double u, double v) {
    double d = 99.;
    auto line = [&](double ax, double ay, double bx, double by) { d = min(d, seg2d(u, v, ax, ay, bx, by)); };
    // Divider, then "OP1".
    line(20.6, 0.2, 21.4, 4.4);
    line(23.4, .3, 25.6, .3), line(23.4, 4.3, 25.6, 4.3), line(23.4, .3, 23.4, 4.3), line(25.6, .3, 25.6, 4.3);
    line(27.2, .3, 27.2, 4.3), line(27.2, 4.3, 29.4, 4.3), line(29.4, 4.3, 29.4, 2.3), line(29.4, 2.3, 27.2, 2.3);
    line(31.6, .3, 31.6, 4.3), line(31.6, 4.3, 30.6, 3.4);
    double words = 99.;
    for (int k = 0; k < 7; k++) words = min(words, op1Letter("ENDGAME"[k], u - 7.6 - 1.75 * k, v - 2.55));
    for (int k = 0; k < 4; k++) words = min(words, op1Letter("GEAR"[k], u - 7.6 - 1.75 * k, v - .1));
    return min(d - .38, words - .22);
}

// Underside: four feet, the recess behind the front one, sensor, label, DPI button and screws.
V op1Underside(double x, double y) {
    bool rgb = model == 4;
    double X = abs(x);
    V pad{0.70, 0.71, 0.72};
    V rim = rgb ? V{0.010, 0.011, 0.013} : V{0.011, 0.011, 0.013};
    V field = rgb ? V{0.024, 0.026, 0.030} : V{0.042, 0.043, 0.046};
    auto paint = [](V& c, V col, double d) { double a = curve(.5 - d / .3); c = c * (1. - a) + col * a; };

    V c = rim;
    paint(c, field, min(rbox(x, y - 60., 16.4, 29.2, 5.), max({20. - y, y - 84., 2.6 - plateEdge(x, y)})));
    paint(c, rim * 1.1, rbox(x, y - 20.9, 23.7, 3.4, 2.0));
    double front = smax(smax(7.6 + 3.2 * sq(x / 22.5) - y, X - 22.6, 7.), y - 17.4, 2.2);
    double rear = smax(smax(100.6 + 0.8 * sq(x / 17.5) - y, y - (112.4 - 5.4 * sq(x / 17.5)), 4.5), X - 17.6, 5.5);
    double sv = y - 84.3, su = X - 21.9 + 0.05 * sv;
    double side = rbox(su, sv, 5.0 + 0.12 * sv, 5.1, su < 0. && sv < 0. ? 3.4 : 2.4);
    paint(c, pad, min({front, rear, side}));
    // Sensor: a raised ring round the window.
    double ring = rbox(x, y - 54.5, 6.9, 7.8, 5.8);
    paint(c, field * 2.1, ring);
    paint(c, field * 0.6, rbox(x, y - 54.8, 3.6, 4.9, 2.6));
    paint(c, V{0.004, 0.005, 0.008}, rbox(x, y - 54.8, 2.2, 3.3, 1.5));
    paint(c, V{0.32, 0.34, 0.38}, rbox(x, y - 54.6, 1.6, 1.0, .3));
    paint(c, rim, rbox(x, y - 67.1, 12.6, 3.3, 1.0));                       // label bar
    paint(c, rim, rbox(x - 5.3, y - 77.5, 4.1, 2.4, 1.6));                  // DPI button
    paint(c, field * 2.4, rbox(x - 5.3, y - 77.5, 2.7, 1.2, 1.1));
    paint(c, V{0.35, 0.36, 0.38}, hypot(x + 12.8, y - 33.2) - 1.0);        // indicator
    double screw = hypot(X - 18., y - 95.3);
    paint(c, V{0.004, 0.004, 0.005}, screw - 1.9);
    paint(c, V{0.03, 0.03, 0.033}, min(rbox(X - 18., y - 95.3, 1.3, .25, .1), rbox(X - 18., y - 95.3, .25, 1.3, .1)));
    // Brand lettering, reading towards the nose.
    V ink = rgb ? V{0.085, 0.09, 0.10} : V{0.16, 0.16, 0.17};
    double u = 70. - y, v = x - 16.6;
    paint(c, ink, min(eggLogoDist(u / .9, v / 1.0) * .9, op1Text(u, v)));
    return c;
}

// Length along the centre line from the nose to y, so the lattice keeps its size down the steep tail.
double op1Arc(double y) {
    static const vector<double> arc = [] {
        vector<double> a(241, 0.);
        for (int i = 1; i <= 240; i++) a[i] = a[i - 1] + hypot(.5, op1Top(i * .5) - op1Top(i * .5 - .5));
        return a;
    }();
    double t = sat(y / 120.) * 240.;
    int i = min(239, int(t));
    return arc[i] + (arc[i + 1] - arc[i]) * (t - i);
}

// The triangle lattice moulded inside the back of the RGB shell. Returns how much the raised line
// catches light here; dent is the shaded side next to it.
double op1Lattice(const Hit& h, double& dent) {
    double x = h.p.x, y = h.p.y;
    dent = 0.;
    double mask = curve((op::latticeHalfW - abs(x)) / 3.) * curve((y - op::latticeY0) / 4.)
                  * curve((op::latticeY1 - y) / 4.) * curve((h.p.z - 7.) / 4.) * curve((.85 - abs(h.n.x)) / .2);
    if (mask <= 0.) return 0.;
    double s = op1Arc(y);
    double best = 99.;
    for (int k = -1; k <= 1; k++) {
        double across = k == 0 ? s : k * .866 * x + .5 * s;
        double d = remainder(across - (k == 0 ? 4. : 2.), op::latticeRow);
        if (abs(d) < abs(best)) best = d;
    }
    dent = mask * gauss((best - 0.75) / 0.45);
    return mask * gauss(best / 0.32);
}

// Faint moulded structure seen through the smoky shell: flank ribs and two screw-post rails.
double op1Inner(const Hit& h) {
    double x = h.p.x, y = h.p.y, z = h.p.z, X = abs(x), a = 0.;
    double flank = curve((abs(h.n.x) - .6) / .2) * curve((z - 3.) / 3.) * curve((28. - z) / 8.);
    for (double at : {23.5, 53.7, 75., 96.}) a = max(a, flank * gauss((y - at) / 0.45));
    if (h.n.z > .5 && y > 49. && y < 80.) {
        double rail = gauss((X - 7.) / 0.55);
        for (double at : {53.5, 57.5, 74., 78.})
            rail = max({rail, gauss((hypot(X - 7., y - at) - 1.2) / .4), rbox(X - 7., y - at, 2.4, .4, .2) < 0. ? 1. : 0.});
        a = max(a, rail);
    }
    return a;
}

// Light given off by the RGB model; the app tints it. Not part of its normal picture.
double op1Light(const Hit& h) {
    double x = h.p.x, y = h.p.y, z = h.p.z;
    if (h.m == Thumb) return 0.05 * gauss((y - 66.) / 22.);
    // Only the shell glows: not the underside, the feet, the wheel or its slot.
    if (h.m != Shell || (z < min(baseZ(x, y) + 0.6, 1.5) && h.n.z < -0.55)
        || (z > topAt(y / len_mm) * 0.45 && slotSDF(x, y) < 0.))
        return 0.;
    double r = hypot(x, (y - op::lightY) * 0.92);
    double low = 0.3 + 0.7 * curve((z - 3.) / 16.);
    double core = 7.0 * gauss(r / 11.5) + 0.55 * gauss(r / 20.);
    double spill = 0.17 * gauss(r / 36.) * curve((y - 34.) / 30.) + 0.016 * gauss((y - 40.) / 24.);
    double dent, line = op1Lattice(h, dent);
    double catching = 1. + 1.3 * line - 0.4 * dent - 0.45 * op1Inner(h);
    // The flanks let less through than the top.
    double facing = 0.55 + 0.45 * curve((h.n.z + 0.1) / 0.7);
    return (core + spill * facing) * low * max(0.2, catching);
}

bool op1Shade(const Hit& h, Surface& s) {
    bool rgb = model == 4;
    double x = h.p.x, y = h.p.y, z = h.p.z;
    V smoke{0.034, 0.035, 0.036};
    if (h.m == Rubber) {
        double phi = atan2(y - wy, z - wz);
        s.ao *= 0.62 + 0.38 * curve((cos(phi * 36.) + 0.20) / 0.40);
    } else if (h.m == Thumb) {
        s.base = rgb ? smoke * 1.15 : V{0.011, 0.012, 0.014};
        s.spec = rgb ? 0.10 : 0.075;
        s.roughness = 18.;
    } else if (h.m == Strain) {
        s.base = V{0.017, 0.017, 0.020};
        s.spec = 0.07;
    }
    if (h.m != Shell) return false;

    s.base = rgb ? smoke : V{0.93, 0.933, 0.94};
    s.lift = !rgb;
    if (rgb) {
        // Clearer over the back, darker at the front; the moulding shows through faintly.
        s.base = s.base * (0.62 + 0.55 * curve((y - 30.) / 40.));
        // Soft shapes of the parts inside, and the clearer rim of a translucent wall.
        double inside_parts = gauss((y - 66.) / 17.) * gauss((z - 13.) / 9.) - gauss((y - 26.) / 11.) * gauss((z - 9.) / 7.);
        s.base = s.base * (1. - 0.35 * inside_parts + 0.9 * sq(1. - sat(abs(h.n.dot(eye)))));
        double dent, line = op1Lattice(h, dent);
        s.base = s.base * (1. + 0.75 * line - 0.25 * dent) * (1. - 0.5 * op1Inner(h));
        // Pale parts of the board behind the flanks.
        if (abs(h.n.x) > .5) s.base = s.base * (1. + 0.9 * gauss((y - 64.) / 6.) * gauss((z - 11.) / 6.) + 0.6 * gauss((y - 44.) / 4.5) * gauss((z - 11.) / 5.));
        s.spec = 0.075;
        s.roughness = 18.0;
    }

    double slot_d = slotSDF(x, y);
    if (y > wy && z > topAt(y / len_mm) * 0.45 && slot_d < 1.2) {
        // The rear wall of the wheel well stays in shadow.
        double lit = 1. - (1. - curve(slot_d / 1.2)) * curve((y - wy) / 6.);
        s.base = s.base * lit + V{0.007, 0.007, 0.009} * (1. - lit);
        s.ao *= 0.3 + 0.7 * lit;
    }
    shadeSlot(h, s);
    shadeSeam(h, s, 0.2, rgb ? V{0.004, 0.004, 0.005} : V{0.055, 0.057, 0.062}, 0.16, 0.36);

    // The base: a black band on the white shell, rising towards the tail and round the cable.
    double band = curve((bandEdge(x, y) - z) / 0.25 + .5);
    if (rgb) {
        s.base = s.base * (1. - 0.45 * band);
        s.base = s.base + V{0.035, 0.038, 0.042} * gauss((z - bandEdge(x, y)) / 0.28);
    } else {
        s.base = s.base * (1. - band) + V{0.012, 0.012, 0.014} * band;
        s.spec = s.spec * (1. - band) + 0.022 * band;
    }
    // The cable's black socket.
    if (y < 9. && rbox(x, z - 4.6, 5.6, 3.4, 2.0) < 0.) {
        s.base = V{0.012, 0.012, 0.014};
        s.spec = 0.02;
    }

    if (x < 0 && y > op::logoY - 1. && y < op::logoY + 11. && z > op::logoZ - 1. && z < op::logoZ + 7.) {
        double d = eggLogoDist((y - op::logoY) / op::logoW, (z - op::logoZ) / op::logoH);
        double ink = curve(.5 - d / .18);
        V col = rgb ? V{0.005, 0.005, 0.006} : V{0.008, 0.008, 0.010};
        s.base = s.base * (1. - ink) + col * ink;
        s.spec = s.spec * (1. - ink) + 0.015 * ink;
    }
    shadeSockets(h, s);
    // A little darkening where the surface turns away, so the white shell stands off a white page.
    if (!rgb) s.ao *= 1. - 0.13 * sq(1. - sat(h.n.dot(eye)));

    if (h.n.z < -0.55 && z < min(baseZ(x, y) + 0.6, 1.5)) {
        s.base = op1Underside(x, y) * (0.86 + 0.14 * gauss(x / 22.));
        return true;
    }
    return false;
}

Body op1Body() {
    Body b;
    b.length = 118.2;
    b.viewY = 44.5;      // the cable needs room ahead of the nose
    b.viewSpan = 168.;
    b.topLine = op1Top;
    b.slantFrom = 108.5; b.slantZ = 8.6; b.slantExp = 1.25; b.slantRun = 11.;
    b.noseBellyZ = 7.; b.midBellyZ = 5.5; b.tailBellyZ = 8.4; b.tailBellyY = 96.;
    b.noseSquare = 3.6; b.bodySquare = 3.7; b.tailSquare = 4.0; b.crown = 7.5;
    b.noseSquareLen = 30.; b.tailSquareFrom = 42.; b.tailSquareLen = 28.;
    b.baseSquare = 5.; b.tailBaseSquare = 3.4; b.baseSquareFrom = 75.; b.baseSquareLen = 35.;
    b.baseTuck = 0.12;
    b.flare = 1.4; b.flareZ = 22.;
    b.halfW = 27.55; b.swell = 2.0; b.swellY = 84.; b.swellLen = 14.;
    b.waist = 1.2; b.waistY = 42.; b.waistLen = 36.;
    b.noseLen = 26.; b.noseExp = 4.0; b.noseFull = 2.5;
    b.tailLen = 27.; b.tailExp = 2.29; b.tailFull = 2.0;
    b.chinTopZ = 10.; b.chinLean = 0.42; b.chinHeel = 1.6; b.chinHeelZ = 2.5;
    b.gapSlit = 1.0; b.gapEndY = 10.; b.gapTaper = 4.; b.slitInner = 3.; b.gapDepth = 1.2;
    b.slitUnderLip = true;
    b.lipZ = 10.9; b.lipRise = 0.335;
    b.seamY0 = 13.; b.seamZ0 = 0.; b.seamSlope = 0.; b.seamBend = 0.;
    b.seamRearY = 47.2; b.seamRearSweep = 0.; b.seamCorner = 3.2; b.seamGrooveEndY = 56.;
    b.wheelY = 21.5; b.wheelZ = 16.9; b.wheelR = 9.8; b.wheelHalfW = 3.4;
    b.slotHalfW = 4.15; b.slotHalfL = 9.2; b.slotDepth = 8.;
    b.hubHalfW = 3.3;
    {
        const double front[9] = {44.7, 20.6, 7.9, 2.25, 0.205, 0., 0., 1.6, 0.8};
        const double rear[9] = {63.7, 23.4, 9.3, 2.3, 0., 0., 0., 0.8, 2.0};
        copy(front, front + 9, b.sideFront);
        copy(rear, rear + 9, b.sideRear);
    }
    b.sideArc[0] = 0.0055; b.sideArc[1] = 0.012;
    b.sideOut = 1.9; b.sideBevel = 0.5;
    b.socketY0 = 30.; b.socketY1 = 80.;
    b.baseBand = 1.9; b.bandRise = 6.7; b.bandRiseFrom = 30.; b.bandRiseExp = 2.6;
    b.bandNose = 0.5; b.housingRise = 4.5; b.housingHalfW = 7.;
    return b;
}

const Mouse op1Mouse{op1Body(), op1TyreCut, op1Shade, op1Extras, nullptr};
const Mouse op1RgbMouse{op1Body(), op1TyreCut, op1Shade, op1Extras, op1Light};
