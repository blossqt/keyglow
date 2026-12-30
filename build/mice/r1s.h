// ATK VXE R1 S (model 2). Published size 120.6 x 64.1 x 37.6 mm.
#pragma once
#include "body.h"

// Fine ribs across the tyre.
double r1sTyreCut(double phi, double xn) {
    double land = curve((cos(phi * 56.) + 0.18) / 0.36);
    return 0.22 * (1. - land) + 0.20 * curve((abs(xn) - 0.86) / 0.14);
}

// Bright rim on each side of the wheel: radius and distance from the middle, from the tyre inwards.
void r1sExtras() {
    double wheel_y = wy, wheel_z = wz;
    for (int side = -1; side <= 1; side += 2) {
        mesh(HubRing, 24, 160, [=](double u, double v) {
            double phi = v * 2. * pi;
            double a = u * pi;
            double rad = 8.75 + 1.0 * cos(a);
            double x = side * (2.85 + 1.05 * power(sin(a), 0.6));
            return V{x, wheel_y + rad * sin(phi), wheel_z + rad * cos(phi)};
        }, true);
    }
}

// Underside: skates, sensor ring, switches.
V r1sUnderside(double x, double y) {
    double sy = y - 60.0;
    V base{0.0135, 0.014, 0.0165};
    double skate_f = rbox(x, y - 16.0, 22.0, 5.8, 4.4);
    double skate_r = max(abs(hypot(x, y - 79.0) - 24.5) - 4.0, 82.5 - y);
    double sensor_ring = rbox(x, sy, 7.6, 10.0, 7.0);
    // The feet stop short of the plate's edge.
    double margin = 1.4 - plateEdge(x, y);
    skate_f = smax(skate_f, margin, 2.);
    skate_r = smax(skate_r, margin, 2.);
    if (skate_f < 0. || skate_r < 0. || (sensor_ring < 0. && rbox(x, sy, 5.2, 7.5, 4.8) > 0.))
        base = V{0.82, 0.83, 0.86};
    if (rbox(x, sy, 5.0, 7.3, 4.6) < 0.) base = V{0.018, 0.020, 0.024};
    if (rbox(x, sy, 2.0, 3.2, 1.4) < 0.) base = V{0.004, 0.006, 0.012};
    if (hypot(x + 0.3, sy - 0.5) < 1.0) base = V{0.15, 0.20, 0.28};
    if (rbox(x + 11.5, sy, 2.4, 3.6, 2.2) < 0.) base = V{0.08, 0.08, 0.10};
    if (rbox(x - 11.5, sy, 2.0, 4.0, 1.0) < 0.) base = V{0.10, 0.10, 0.12};
    if (rbox(x, y - 81.5, 6.2, 3.8, 1.6) < 0.) base = V{0.012, 0.013, 0.016};
    return base * (0.86 + 0.14 * gauss(x / 22.));
}

bool r1sShade(const Hit& h, Surface& s) {
    double x = h.p.x, y = h.p.y, z = h.p.z, X = abs(x);
    if (h.m == Rubber) {
        double phi = atan2(y - wy, z - wz);
        s.ao *= 0.66 + 0.34 * curve((cos(phi * 56.) + 0.18) / 0.36);
        s.spec = 0.085;
        s.roughness = 12.;
    } else if (h.m == HubRing) {
        s.base = V{0.78, 0.79, 0.82};
        s.spec = 0.14;
        s.roughness = 18.0;
        s.ao *= 0.55 + 0.45 * curve((z - topAt(wy / len_mm) + 2.5) / 5.0);
    } else if (h.m == Hub) {
        // Spokes of the wheel inside the rims.
        double phi = atan2(y - wy, z - wz);
        if (hypot(y - wy, z - wz) > 3.0 && cos(phi * 5.) > 0.9) s.base = V{0.50, 0.51, 0.54};
    } else if (h.m == Thumb) {
        s.base = V{0.017, 0.018, 0.022};
        s.spec = 0.12;
        s.roughness = 13.;
    }
    if (h.m != Shell) return false;

    // Matte black with broad soft highlights.
    s.base = V{0.017, 0.018, 0.021};
    s.spec = 0.062;
    s.roughness = 7.5;
    shadeSlot(h, s);
    shadeSeam(h, s, 0.22, V{0.003, 0.003, 0.005}, 0.45, 0.6);
    // Flat centre strip with its indicator light.
    if (y < wy - 9.0 && X < body->bridgeHalfW - 0.2 && z >= seamZ(y) - 0.4) {
        s.base = V{0.018, 0.019, 0.023};
        double led = rbox(x, y - 9.9, 1.75, 0.52, 0.50);
        if (led < 0.) {
            s.base = V{0.26, 0.28, 0.32};
            s.glow = V{0.02, 0.025, 0.03};
        } else if (led < 0.35) {
            s.ao *= 0.5;
        }
    }
    // Thin base plate below a parting line.
    double edge = bandEdge(x, y);
    if (z < edge + 0.6) {
        double band = curve((edge - z) / 0.25 + .5);
        double line = curve((0.22 - abs(z - edge - 0.3)) / 0.16 + .5);
        s.base = s.base * (1. - band) + V{0.012, 0.013, 0.016} * band;
        s.spec = s.spec * (1. - band) + 0.030 * band;
        s.base = s.base * (1. - line) + V{0.080, 0.084, 0.096} * line;
    }
    // USB-C port housing in the nose.
    if (y < 9. && z < seamZ(y) - 1.) {
        double ud = rbox(x, z - 7.4, 6.1, 2.9, 1.7);
        double plug = rbox(x, z - 7.2, 4.2, 1.5, 1.4);
        if (ud < 0.) {
            s.base = plug < 0. ? V{0.002, 0.002, 0.003} : V{0.011, 0.012, 0.015};
            s.spec = 0.008;
        } else if (ud < 0.6) {
            s.base = V{0.085, 0.090, 0.105};
        }
    }
    shadeSockets(h, s);
    if (eye.z < -0.01 && h.n.z < -0.55 && z < baseZ(x, y) + 0.3 && (y > 80. || plateEdge(x, y) < 1. || z < 0.04)) {
        s.base = r1sUnderside(x, y);
        return true;
    }
    return false;
}

Body r1sBody() {
    Body b;
    b.length = 120.6;
    b.viewY = 60.3;
    // Side profile: a long button slope, the hump behind the middle and a round fall to the tail.
    b.humpZ = 37.6; b.humpY = 71.;
    b.riseA = 28.4; b.riseB = -8.0; b.noseRound = 1.0; b.noseRoundLen = 3.5;
    b.fallA = 18.4; b.fallB = 10.4; b.fallLen = 50.;
    // Undercut below the tail edge.
    b.slantFrom = 90.; b.slantZ = 9.6; b.slantRun = 13.; b.slantExp = 1.7;
    b.noseBellyZ = 10.5; b.midBellyZ = 10.; b.tailBellyZ = 8.6; b.tailBellyY = 90.;
    b.noseSquare = 3.3; b.bodySquare = 3.0; b.tailSquare = 2.3;
    b.halfW = 30.2; b.swell = 1.75; b.swellY = 87.; b.swellLen = 17.;
    b.waist = 0.45; b.waistY = 45.; b.waistLen = 17.;
    b.noseLen = 17.; b.noseExp = 2.3; b.tailLen = 33.; b.tailExp = 2.42;
    b.chinTopZ = 12.5; b.chinLean = 0.36; b.chinHeel = 5.0; b.chinHeelZ = 9.; b.leanEndY = 34.; b.leanFade = 14.;
    // Open slit under the lips, highest at the corners.
    b.gapSlit = 3.5; b.gapEndY = 18.; b.gapTaper = 7.; b.gapDepth = 1.4;
    b.gapFadeY = 17.; b.gapFadeLen = 8.; b.slitInner = 4.1;
    b.gapTone = 0.05; b.gapCentreDrop = 0.45; b.gapCornerX = 24.;
    b.ribInner = 11.5; b.ribOuter = 20.;
    b.lipZ = 13.9; b.lipRise = 0.17;
    b.seamY0 = 12.; b.seamZ0 = 16.1; b.seamSlope = 0.30; b.seamBend = -0.0028;
    b.seamRearY = 52.3; b.seamRearSweep = 0.; b.seamCorner = 5.0; b.seamGrooveEndY = 58.;
    b.bridgeHalfW = 4.1; b.bridgeDepth = 0.45;
    b.wheelY = 25.4; b.wheelZ = 21.6; b.wheelR = 10.2; b.wheelHalfW = 3.0;
    b.slotHalfW = 4.6; b.slotHalfL = 10.7; b.slotDepth = 8.5;
    b.tyreCrown = 0.3; b.hubHalfW = 3.3; b.hubInset = 0.1; b.hubDrop = 2.3;
    // Long thin side buttons: round outer ends, flat facing ends.
    {
        const double front[9] = {44.4, 21.2, 7.4, 2.2, 0.08, 0., 0., 2.2, 0.7};
        const double rear[9] = {62.3, 22.4, 7.6, 2.2, 0.03, 0., 0., 0.7, 2.2};
        copy(front, front + 9, b.sideFront);
        copy(rear, rear + 9, b.sideRear);
    }
    b.sideOut = 1.15; b.sideBevel = 0.75; b.sideDome = 0.; b.sideCrown = 0.45;
    b.socketY0 = 30.; b.socketY1 = 76.;
    b.baseBand = 2.3; b.bandRise = 5.5; b.bandRiseFrom = 90.;
    return b;
}

const Mouse r1sMouse{r1sBody(), r1sTyreCut, r1sShade, r1sExtras, nullptr};
