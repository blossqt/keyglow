// Writes one mouse as a solid model: NAME.parts (grids of points) and NAME.atlas (its surface, one
// record per dot). solid.py turns the two into the mesh and pictures that the preview draws.
//   g++ -O2 -std=c++17 -pthread solid.cpp -o solid      then: solid MODEL NAME
// MODEL: 0 Maya X, 1 Maya X V2, 2 VXE R1 S, 3 OP1 8K, 4 OP1 RGB.
#define SOLID
#include <cstdio>
#include <cstdlib>
#include <string>
#include <thread>
#include "body.h"
#include "maya.h"
#include "r1s.h"
#include "op1.h"
struct Rect { int x, y, w, h; bool turned; };   // turned: v runs along x
const int AW = 2048, AH = 2048, SHELL_H = 1600, PAD = 4;
struct Texel { float base[3], ao, spec, rough, lit, n[3], light; };
template <typename F> void split(int n, F f) {
    vector<thread> t; for (int k = 0; k < 4; k++) t.emplace_back([=] { for (int j = k; j < n; j += 4) f(j); });
    for (auto& x : t) x.join();
}
int main(int argc, char** argv) {
    if (argc != 3) { fprintf(stderr, "solid MODEL NAME\n"); return 2; }
    model = atoi(argv[1]); string out = argv[2];
    const Mouse* mice[] = {&mayaMouse, &mayaMouse, &r1sMouse, &op1Mouse, &op1RgbMouse};
    mouse = mice[model]; body = &mouse->body;
    len_mm = body->length; wy = body->wheelY; wr = body->wheelR; whw = body->wheelHalfW; wz = body->wheelZ;
    modelMouse();
    vector<Rect> rects; int X = 0, Y = SHELL_H, rowH = 0;
    for (auto& p : parts) {
        if (p.m == Shell) { rects.push_back({0, 0, AW, SHELL_H, false}); continue; }
        int w = p.m == Thumb ? 160 : 1000, h = p.m == Thumb ? 200 : p.m == HubRing ? 40 : p.m == Rubber ? 160 : p.m == Hub ? 100 : 60;
        if (X + w > AW) { X = 0; Y += rowH; rowH = 0; }
        if (Y + h > AH) { fprintf(stderr, "atlas full\n"); return 1; }
        rects.push_back({X, Y, w, h, true}); X += w; rowH = max(rowH, h);
    }
    vector<Texel> atlas(AW * AH, Texel{{0, 0, 0}, 1, 0, 8, 1, {0, 0, 1}, 0});
    vector<V> at(AW * AH);
    FILE* fm = fopen((out + ".parts").c_str(), "wb");
    // points of the original grids, for the meshes and the hollows
    vector<vector<V>> grids;
    for (size_t k = 0; k < parts.size(); k++) {
        auto& p = parts[k]; auto& r = rects[k];
        vector<V> g((p.nu + 1) * (p.nv + 1));
        split(p.nv + 1, [&](int j) { for (int i = 0; i <= p.nu; i++) g[j * (p.nu + 1) + i] = p.f(p.wrap && i == p.nu ? 0. : double(i) / p.nu, double(j) / p.nv); });
        int head[4] = {p.m, p.nu, p.nv, p.wrap}; fwrite(head, 4, 4, fm);
        for (int j = 0; j <= p.nv; j++) for (int i = 0; i <= p.nu; i++) {
            V q = g[j * (p.nu + 1) + i]; double a = double(i) / p.nu, b = double(j) / p.nv; if (r.turned) swap(a, b);
            int pad = r.turned ? PAD : 0;
            float v[5] = {(float)q.x, (float)q.y, (float)q.z, float((r.x + pad + .5 + a * (r.w - 1 - 2 * pad)) / AW), float((r.y + pad + .5 + b * (r.h - 1 - 2 * pad)) / AH)};
            fwrite(v, 4, 5, fm);
        }
        grids.push_back(g);
    }
    fclose(fm);
    for (size_t k = 0; k < parts.size(); k++) {
        auto& p = parts[k]; auto& r = rects[k]; int pad = r.turned ? PAD : 0;
        vector<V> q(r.w * r.h);
        auto uv = [&](int x, int y, double& u, double& v) {
            u = sat(double(x - pad) / (r.w - 1 - 2 * pad)); v = sat(double(y - pad) / (r.h - 1 - 2 * pad)); if (r.turned) swap(u, v);
        };
                split(r.h, [&](int y) { for (int x = 0; x < r.w; x++) { double u, v; uv(x, y, u, v); q[y * r.w + x] = p.f(p.wrap && u >= 1. ? 0. : u, v); } });
        V mid{}; for (auto& a : q) mid = mid + a * (1. / q.size());
        double side = 0;
        double du = .6 / 720, dv = .6 / 760; if (p.m != Shell) { du = .4 / p.nu; dv = .4 / p.nv; }
        vector<V> n(q.size());
        split(r.h, [&](int y) { for (int x = 0; x < r.w; x++) {
            double u, v; uv(x, y, u, v);
            auto wrapU = [&](double a) { return p.wrap ? a - floor(a) : sat(a); };
            V c = (p.f(wrapU(u + du), v) - p.f(wrapU(u - du), v)).cross(p.f(u, min(1., v + dv)) - p.f(u, max(0., v - dv)));
            n[y * r.w + x] = c.len() < 1.e-12 ? V{0, v < .5 ? -1. : 1., 0} : c.norm();
        } });
        for (size_t i = 0; i < q.size(); i++) if (n[i].len() > .5) side += n[i].dot((q[i] - mid));
        if (side < 0) for (auto& a : n) a = a * -1.;
        if (p.m == Shell) for (int x = 0; x < r.w; x++) { n[x] = {0, -1, 0}; n[(r.h - 1) * r.w + x] = {0, 1, 0}; }
        split(r.h, [&](int y) { for (int x = 0; x < r.w; x++) {
            V nn = n[y * r.w + x]; auto& t = atlas[(r.y + y) * AW + r.x + x];
            at[(r.y + y) * AW + r.x + x] = q[y * r.w + x];
            float acc[8] = {}; int nx = p.m == Shell && nn.z < -.5 ? 6 : 2, ny = 2;
            for (int sy = 0; sy < ny; sy++) for (int sx = 0; sx < nx; sx++) {
                double u, v, ou = (sx + .5) / nx - .5, ov = (sy + .5) / ny - .5;
                u = sat((x - pad + ou) / (r.w - 1 - 2 * pad)); v = sat((y - pad + ov) / (r.h - 1 - 2 * pad)); if (r.turned) swap(u, v);
                Hit h; h.p = p.f(p.wrap && u >= 1. ? 0. : u, v); h.n = nn; h.m = p.m; h.gap = p.m == Shell && h.p.y < body->gapEndY + 3. ? vertexGap : -1;
                eye = h.n.z < -.3 ? V{0, 0, -1} : h.n;
                Surface s;
                if (h.m == Rubber) { s.base = V{0.016, 0.016, 0.019}; s.spec = 0.06; s.roughness = 16.0; }
                else if (h.m == Hub) { s.base = V{0.022, 0.023, 0.028}; s.spec = 0.04; }
                else if (h.m == Thumb) { s.base = V{0.015, 0.016, 0.019}; s.spec = 0.095; s.roughness = 20.; }
                else if (h.m == Cable || h.m == Strain) { s.base = V{0.014, 0.014, 0.017}; s.spec = h.m == Strain ? 0.045 : 0.025; s.roughness = 12.; }
                if (mouse->shade(h, s)) { s.spec = .03; s.roughness = 9.; s.ao = 1.; }     // the underside
                else {
                    if (h.m == Rubber) s.ao *= 0.42 + 0.58 * curve((h.p.z - topAt(wy / len_mm) + 1.5) / 5.0);
                    s.ao *= 0.88 + 0.12 * curve(h.p.z / 8.0);
                }
                double open = 0.;
                if (h.m == Shell && body->gapSlit > 0.) {
                    open = curve(h.gap / 0.16 + .5);
                    if (open > 0.) {
                        double y0 = h.p.y - body->gapDepth * curve((body->gapFadeY - h.p.y) / body->gapFadeLen);
                        double low = sat((seamZ(y0) - h.p.z) / max(.2, slitHeight(y0)));
                        double c = (0.022 + 0.026 * low) * body->gapTone; V in{c, c, c * 1.1};
                        double fromRib = min(abs(abs(h.p.x) - body->ribInner), abs(abs(h.p.x) - body->ribOuter));
                        double rib = curve((body->ribHalfW - fromRib) / 0.16 + .5);
                        in = in * (1. - rib) + s.base * 0.56 * rib;
                        s.base = s.base * (1. - open) + in * open;
                    }
                }
                V b = s.base + s.glow;
                double li = mouse->light ? 1. - exp(-mouse->light(h)) : 0.;
                double add[8] = {b.x, b.y, b.z, s.ao, s.spec, s.roughness, 1. - open, li};
                for (int k = 0; k < 8; k++) acc[k] += add[k] / (nx * ny);
            }
            t = {{acc[0], acc[1], acc[2]}, acc[3], acc[4], acc[5], acc[6], {(float)nn.x, (float)nn.y, (float)nn.z}, acc[7]};
        } });
    }
    // The hollows' shadow: the pictures' own measure, averaged over 48 directions.
    W = H = 900; center = {0, body->viewY, 18}; scale = W / 150.;
    const int S = 4, CW = AW / S, CH = AH / S; vector<double> sum(CW * CH), weight(CW * CH);
    V turnTo;
    for (int k = 0; k < 48; k++) {
        double z = 1. - 2. * (k + .5) / 48, a = 2.39996 * k, c = sqrt(1. - z * z);
        eye = {c * cos(a), c * sin(a), z}; turnTo = eye; rightV = V{-sin(a), cos(a), 0}; up = eye.cross(rightV);
        depth.assign(W * H, Hit{});
        for (size_t m = 0; m < parts.size(); m++) { int nu = parts[m].nu, nv = parts[m].nv; auto& g = grids[m];
            vector<Vertex> vs(g.size()); for (size_t i = 0; i < g.size(); i++) vs[i] = {g[i], eye, project(g[i]), 0};
            for (int j = 0; j < nv; j++) for (int i = 0; i < nu; i++) { int o = j * (nu + 1) + i;
                triangle(vs[o], vs[o + 1], vs[o + nu + 2], parts[m].m); triangle(vs[o], vs[o + nu + 2], vs[o + nu + 1], parts[m].m); } }
        split(CH, [&](int cy) { eye = turnTo; for (int cx = 0; cx < CW; cx++) {
            int o = (cy * S + S / 2) * AW + cx * S + S / 2; V p = at[o]; auto& t = atlas[o]; V n{t.n[0], t.n[1], t.n[2]};
            double f = n.dot(eye); if (f < .15) continue; V s = project(p); int ix = s.x + .5, iy = s.y + .5;
            if (ix < 0 || iy < 0 || ix >= W || iy >= H || depth[iy * W + ix].z > s.z + .5) continue;
            double ao = 1.;
            for (int q = 0; q < 12; q++) { double an = 2.4 * q, rad = scale * (0.30 + 0.052 * q * q);
                int i = ix + int(cos(an) * rad), j = iy + int(sin(an) * rad); if (i < 0 || j < 0 || i >= W || j >= H) continue;
                auto& other = depth[j * W + i]; if (other.z < -400) continue; V d = other.p - p; double d2 = d.dot(d);
                if (d2 > .05) ao -= 0.13 * sat(n.dot(d) / sqrt(d2) - 0.06) / (1. + d2 * 0.04); }
            sum[cy * CW + cx] += max(.28, ao) * f; weight[cy * CW + cx] += f;
        } });
    }
    vector<float> hollow(CW * CH); for (int i = 0; i < CW * CH; i++) hollow[i] = weight[i] > .3 ? sum[i] / weight[i] : .5;
    FILE* f = fopen((out + ".atlas").c_str(), "wb"); fwrite(atlas.data(), sizeof(Texel), atlas.size(), f); fwrite(hollow.data(), 4, hollow.size(), f); fclose(f);
}
