// Offline parametric mouse models and orthographic studio renderer. Units in mm.
// Original procedural geometry for the supported mouse shells and surface details.
// g++ -O3 -std=c++17 studio.cpp -lgdiplus -o studio.exe
// studio.exe model(0..4) width azimuth elevation output.png [zoom|light]
// zoom frames the wheel; light writes an opaque grey picture of the light the mouse gives
// off (only model 4 has any), framed like the normal one and sRGB encoded.
#include <windows.h>
#include <gdiplus.h>
#include <cstdio>
#include <cstdlib>
#include <string>

#include "body.h"
#include "maya.h"
#include "r1s.h"
#include "op1.h"

int main(int argc, char** argv) {
    if (argc < 6) return 1;
    model = atoi(argv[1]);
    const Mouse* mice[] = {&mayaMouse, &mayaMouse, &r1sMouse, &op1Mouse, &op1RgbMouse};
    if (model < 0 || model > 4) return 1;
    mouse = mice[model];
    body = &mouse->body;
    const string mode = argc > 6 ? argv[6] : "";
    if (mode != "" && mode != "zoom" && mode != "light") return 1;

    len_mm = body->length;
    wy = body->wheelY;
    wr = body->wheelR;
    whw = body->wheelHalfW;
    wz = body->wheelZ;

    double az = atof(argv[3]) * pi / 180.;
    double el = atof(argv[4]) * pi / 180.;
    eye = {-cos(az) * cos(el), sin(az) * cos(el), sin(el)};
    rightV = {sin(az), cos(az), 0};
    up = rightV.cross(eye);

    int out_size = atoi(argv[2]);
    int aa = out_size >= 320 ? 2 : 1;
    W = out_size * aa;
    H = W;
    bool zoom = mode == "zoom", lights = mode == "light";
    center = {0, zoom ? (wy + 16.0) : body->viewY, zoom ? (wz + 3.0) : 18.0};
    scale = W / (zoom ? 54.0 : body->viewSpan);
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
                double glow = 0.;
                int hits = 0;
                for (int j = y; j < y + aa; j++) {
                    for (int i = x; i < x + aa; i++) {
                        auto& h = depth[i + j * W];
                        if (h.z < -400) continue;
                        hits++;
                        if (lights) glow += mouse->light ? 1. - exp(-mouse->light(h)) : 0.;
                        else total = total + shade(h, i, j);
                    }
                }
                if (hits && !zoom && (x == 0 || x == W - aa || y == 0 || y == H - aa)) return 3;
                auto srgb = [](double v) { return int(255. * pow(sat(v), 1. / 2.2) + 0.5); };
                if (lights) {
                    // Opaque: black wherever there is no mouse or no light.
                    int grey = srgb(glow / (aa * aa));
                    result.SetPixel(x / aa, y / aa, Gdiplus::Color(255, grey, grey, grey));
                } else if (hits) {
                    result.SetPixel(x / aa, y / aa, Gdiplus::Color(255 * hits / aa / aa,
                                    srgb(total.x / hits), srgb(total.y / hits), srgb(total.z / hits)));
                }
            }
        }
        CLSID png = {0x557cf406, 0x1a04, 0x11d3, {0x9a, 0x73, 0x00, 0x00, 0xf8, 0x1e, 0xf3, 0x2e}};
        string name = argv[5];
        if (result.Save(wstring(name.begin(), name.end()).c_str(), &png, nullptr) != Gdiplus::Ok) return 2;
    }
    Gdiplus::GdiplusShutdown(token);
    return 0;
}
