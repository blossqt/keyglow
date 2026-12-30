// The mouse drawn live, in the same studio light as body.h's shade(). The lights stay still in the room.
cbuffer View : register(b0) {
    float4 right, up, eye, middle;      // right.w: 1 for a white shell; up.w: how much its edges darken;
                                        // eye.w: the camera's distance; middle.w: the width shown, both in mm
    float4 lights[7];                   // key, fill, rim, three shines, the room's own up
    float4 glow;                        // the mouse's own light, dimmed to its brightness
};
Texture2D colours : register(t0);
Texture2D normals : register(t1);
Texture2D materials : register(t2);
Texture2D lamps : register(t3);          // black when the mouse has no light
SamplerState smooth_ : register(s0);
struct Seen { float4 at : SV_Position; float2 place : B; float3 from : C; };

Seen vertex(float3 at : A, float2 place : B) {
    Seen s;
    float3 p = at - middle.xyz;
    float3 v = float3(dot(p, right.xyz), dot(p, up.xyz), dot(p, eye.xyz));
    float w = 1 - v.z / eye.w;
    s.at = float4(v.xy * 2 / middle.w, (.5 - v.z / 400) * w, w);
    s.place = place;
    s.from = p;
    return s;
}

float lit_by(float3 v, int light) { return saturate(dot(v, lights[light].xyz)); }

float4 pixel(Seen i) : SV_Target {
    float3 base = pow(colours.Sample(smooth_, i.place).rgb, 2.2);
    float3 n = normalize(normals.Sample(smooth_, i.place).rgb * 2 - 1);
    float3 m = materials.Sample(smooth_, i.place).rgb;
    float rough = max(m.b * 32, 3);
    float3 e = normalize(eye.xyz * eye.w - i.from), r = reflect(-e, n);
    float diffuse = .24 + .48 * lit_by(n, 0) + .24 * lit_by(n, 1) + .12 * lit_by(n, 2) + .06 * lit_by(n, 6);
    if (right.w > 0) diffuse = lerp(diffuse, .36 + .57 * diffuse, smoothstep(.4, .6, base.r));
    base *= 1 - up.w * pow(1 - saturate(dot(n, e)), 2);
    float shine = .90 * pow(lit_by(r, 3), rough) + .75 * pow(lit_by(r, 4), rough * 1.25) + .38 * pow(lit_by(r, 5), rough * 1.4);
    float edge = pow(1 - saturate(dot(n, e)), 3.8);
    float3 c = (base * diffuse + float3(.95, .96, 1) * (m.g * .25 * shine + (.055 + .05 * lit_by(n, 6)) * edge)) * m.r;
    c = pow(lerp(base, c, smoothstep(0, .12, m.b)), 1 / 2.2);      // the front slit is drawn as painted
    float lamp = lamps.Sample(smooth_, i.place).r;
    float3 light = 1 - (1 - lamp * glow.rgb) * (1 - pow(lamp, 4) * max(glow.r, max(glow.g, glow.b)));    // white where hottest
    c = 1 - (1 - saturate(c)) * (1 - light);
    c += (frac(sin(dot(i.at.xy, float2(12.9898, 78.233))) * 43758.5) - .5) / 255;
    return float4(saturate(c), 1);
}
