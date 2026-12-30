// Offline parametric mouse models and orthographic studio renderer. Units in mm.
// g++ -O3 -std=c++17 studio.cpp -lgdiplus -o studio.exe
// studio.exe model(0..4) width azimuth elevation output.png [zoom]
#include <windows.h>
#include <gdiplus.h>
#include <cmath>
#include <algorithm>
#include <vector>
#include <cstdio>
#include <string>
using namespace std;
constexpr double pi=3.141592653589793;
inline double sat(double x){return clamp(x,0.,1.);}
inline double curve(double x){x=sat(x);return x*x*(3-2*x);}
inline double sq(double x){return x*x;}
inline double gauss(double x){return exp(-x*x);}
inline double power(double x,double e){return copysign(pow(abs(x),e),x);}
struct V{
 double x=0,y=0,z=0;
 V operator+(V b)const{return {x+b.x,y+b.y,z+b.z};}
 V operator-(V b)const{return {x-b.x,y-b.y,z-b.z};}
 V operator*(double b)const{return {x*b,y*b,z*b};}
 V operator*(V b)const{return {x*b.x,y*b.y,z*b.z};}
 double dot(V b)const{return x*b.x+y*b.y+z*b.z;}
 V cross(V b)const{return {y*b.z-z*b.y,z*b.x-x*b.z,x*b.y-y*b.x};}
 V norm()const{return *this*(1/sqrt(max(1.e-18,dot(*this))));}
};
constexpr V white{1,1,1},black{.012,.012,.015};
V mix(V a,V b,double f){return a+(b-a)*sat(f);}
int model;bool maya,atk,op,rgb,v2;
double len,wy,wz,wr;
V eye,rightV,up,center;
int W,H;
double scale;
enum Mat{Shell,Rubber,Hub,Thumb,Seat,Cable,Strain};
struct Hit{float z=-500;V p,n; Mat m;};
vector<Hit> depth;
struct Vertex{ V p,n,s; };
V project(V p){p=p-center;return {W*.5+p.dot(rightV)*scale,H*.5-p.dot(up)*scale,p.dot(eye)};}
void triangle(Vertex a,Vertex b,Vertex c,Mat mat){
 V e=b.s-a.s,f=c.s-a.s;
 double area=e.x*f.y-e.y*f.x;
 if(abs(area)<1.e-10)return;
 int x1=max(0,(int)ceil(min({a.s.x,b.s.x,c.s.x}))),x2=min(W-1,(int)floor(max({a.s.x,b.s.x,c.s.x})));
 int y1=max(0,(int)ceil(min({a.s.y,b.s.y,c.s.y}))),y2=min(H-1,(int)floor(max({a.s.y,b.s.y,c.s.y})));
 for(int y=y1;y<=y2;y++)for(int x=x1;x<=x2;x++){
   double u=((x-a.s.x)*f.y-(y-a.s.y)*f.x)/area,v=((y-a.s.y)*e.x-(x-a.s.x)*e.y)/area;
   if(u< -1.e-8 || v< -1.e-8 || u+v>1.00000001)continue;
   double z=a.s.z+u*e.z+v*f.z;
   auto &h=depth[y*W+x];
   if(z<=h.z)continue;
   V n=(a.n*(1-u-v)+b.n*u+c.n*v).norm();
   h={(float)z,a.p*(1-u-v)+b.p*u+c.p*v,n.dot(eye)<0?n*(-1):n,mat};
 }
}
template<typename F>void mesh(Mat m,int nu,int nv,F fun){
 vector<Vertex> last(nu+1),row(nu+1);
 for(int j=0;j<=nv;j++){
  for(int i=0;i<=nu;i++){
   double u=double(i)/nu,v=double(j)/nv,d=.00001;
   V pos=fun(u,v),du=fun(u+d,v)-fun(u-d,v),dv=fun(u,v+d)-fun(u,v-d);
   row[i]={pos,du.cross(dv).norm(),project(pos)};
   if(i&&j){triangle(last[i-1],last[i],row[i],m);triangle(last[i-1],row[i],row[i-1],m);}
  }
  last.swap(row);
 }
}
// Cubic Hermite section lofts from the nose to the rear. End sections close on rounded caps.
template<size_t N>double spline(double t,const double (&a)[N]){
 t=clamp(t,0.,.999999999)*(N-1);int i=int(t);double f=t-i;
 double p=a[max(i-1,0)],q=a[i],r=a[i+1],s=a[min(i+2,int(N)-1)];
 return q+.5*f*((r-p)+f*(2*p-5*q+4*r-s+f*(3*(q-r)+s-p)));
}
double width(double t){
 double a=maya?spline(t,{28.,30.4,31.2,31.,30.1,29.65,30.4,31.9,32.8,32.,31.}):
          atk?spline(t,{27.,29.4,29.8,29.6,29.4,29.7,30.7,32.,32.4,32.,32.}):
              spline(t,{25.,27.,27.3,26.7,26.,25.9,26.7,28.6,30.65,30.1,30.});
 double start=maya?.133:.095;
 if(t<start)a*=sqrt(max(.000001,1-pow(1-t/start,maya?2.45:2.9)));
 if(t>.726)a*=sqrt(max(.000001,1-pow((t-.726)/.274,2.15)));
 return a;
}
double top(double t){
 double a=maya?spline(t,{13.6,19.7,25.7,31.75,36.4,39.2,39.15,36.8,31.9,23.,12.}):
          atk?spline(t,{12.6,17.7,22.5,27.6,32.6,36.3,37.6,36.5,31.6,23.1,12.}):
              spline(t,{12.,17.6,22.4,27.4,32.1,35.7,37.2,36.2,31.3,22.9,12.});
 double end=1-sqrt(max(.000001,1-sq(max(0.,(t-.87)/.13))));
 return a-5.1*end-.85*gauss(t/.02);
}
V shell(double u,double v){
 double t=.5-.5*cos(v*pi),th=(u-.5)*2*pi;
 double y=t*len,x=power(sin(th),.69),c=cos(th);
 double peak=top(t),bottom=.24+1.45*gauss(t/.05)+.6*gauss((1-t)/.06);
 double back=curve((t-.53)/.32);
 double side=(1-back)*(bottom+(peak-bottom)*(.40+.045*sin(pi*t)))+back*6.9;
 double z=side+(c>=0?(peak-side)*power(c,.91+.08*back):(side-bottom)*power(c,.10));
 double grip=gauss((t-.405)/.215);
 if(c>0) z-=grip*0.7*sq(x)+gauss((abs(x)-.51)/.32)*curve((.5-t)*6)*1.1;
 if(maya && c>0) z-=2.4*curve((5.2-abs(x*width(t)))/.68)*curve((21-y)/5);
 // The rear dome converges to the heel along a circular section.
 if(c>=0 && back>0){
   double f=curve((t-.52)/.43);
   x=x*(1-f)+sin(th)*f;
 }
 double xx=x*(width(t)+grip*(z-side)*.097*sq(x)*sq(x));
 // Inset the bottom plate at both ends, leaving the upper buttons overhanging the nose.
 y+=4.0*curve((.18-t)/.18)*curve((13-z)/13)-4.1*curve((t-.74)/.24)*sq(sat((6.9-z)/6.9));
 xx*=1-.027*sq(sat((6.9-z)/6.9));
 return {xx,y,z};
}
void modelMouse(){
 mesh(Shell,148,188,shell);
 // A rubber tyre with curved shoulders. Grooves displace the surface of the wheel.
 mesh(Hub,32,60,[](double u,double v){
  double phi=u*2*pi,b=v*pi;
  return V{(atk?4.28:4.15)*power(cos(b),.32),wy+3.6+wr*.93*power(sin(b),.32)*sin(phi),wz+wr*.93*power(sin(b),.32)*cos(phi)};
 });
 mesh(Rubber,44,320,[](double u,double v){
  double a=(u-.5)*pi,phi=(v-.5)*2*pi;
  double x=sin(a),r=wr-(maya?1.25:.5)*(1-cos(a));
  if(maya){
   double pos=phi*wr-1.04*sin(x*3.24);
   double groove=abs(remainder(pos,3.2));
   r-=.31*gauss(groove/.19)+.19*gauss((abs(x)-.88)/.045);
  }else r-=.26*pow(.5+.5*cos(phi*(atk?74:44)),2.);
  return V{x*(atk?3.25:3.97),wy+3.6+r*sin(phi),wz+r*cos(phi)};
 });
 for(int k=0;k<2;k++){
  double sy=(maya?47:op?42:44)+k*(maya?18:17);
  for(int b=0;b<2;b++)mesh(b?Thumb:Seat,44,36,[=](double u,double v){
   double a=u*2*pi,h=(v-.5)*pi;
   double f=power(sin(h),maya?.43:.68),y=sy+(maya?(k?7.3:9.2):7.9)*f;
   double z=top(y/len)*.52+(op?-.2:0)+power(cos(h),maya?.25:.48)*power(sin(a),.62)*(b?2.45:2.68);
   double x=-width(y/len)-.085*(z-top(y/len)*.42)+(b?-.48:.08)-(b?1.37:.68)*power(cos(h),.51)*power(cos(a),.53);
   return V{x,y,z};
  });
 }
 if(op){
  for(int i=0;i<2;i++)mesh(i?Strain:Cable,24,110,[=](double u,double v){
    double a=u*2*pi,s=i?13*v-5:21*v+5;
    double r=i?1.95+.28*gauss(remainder(s,2.)/.65):1.49+.04*cos(s*11+9*a);
    return V{r*cos(a)+.017*sq(max(s-10.,0.)),-s,7.5+r*sin(a)+.27*s-.0068*s*s};
  });
 }
}

double box(double x,double y,double a,double b,double r){
 x=abs(x)-a+r;y=abs(y)-b+r;
 return hypot(max(x,0.),max(y,0.))+min(0.,max(x,y))-r;
}
V shade(Hit h,int ix,int iy){
 double x=h.p.x,y=h.p.y,z=h.p.z,X=abs(x),t=y/len;
 V n=h.n,base=black,glow{};
 double spec=.052,ao=1;
 if(h.m==Shell){
   base=rgb?V{.045,.052,.063}:atk?V{.018,.018,.021}:v2?V{.51,.34,.75}:V{.775,.789,.819};
   double height=top(t),w=width(t);
   double gap=box(x,y-wy,atk?4.95:4.82,9.45,1.9);
   double stop=maya?58-6*sq(x/29):atk?51:47;
   double offset=maya?2.05:2.0;
   double border=box(x,y-stop/2,w-offset,stop/2,1.65);
   if(y<stop-3)border=X-w+offset;
   if(y<22){
     double blend=curve((y-7)/15);
     border=(1-blend)*((maya?9.7:8.3)+y*.36-z)+blend*(X-w+offset);
   }
   double seam=min(abs(border),max({X,y-stop,border}));
   if(maya && y<wy)seam=min(abs(border),abs(X-4.94));
   if(atk&&y<wy+8.)seam=min(abs(border),min(abs(X-4.55),max(X,wy-y)));


   if(z>height*.49){
    double edge=min(gap,seam-(.225+(maya?.5:.105)*curve((24-y)/14)));
    if(maya && X<4.85 && y<wy)base=base*.71;
    if(atk && y<wy-9. && X<4.55)base={.035,.037,.041};
    if(atk && box(x,y-9,1.8,.53,.51)<0)base={.35,.37,.39};
    ao*=1-.33*gauss(max(0.,edge)/.43);
    if(edge<0){base={.008,.008,.011};spec=.009;}
    else if(edge<.47){base=base*(1+.29*gauss((edge-.22)/.14));spec=.12;}
    ao*=1-.43*gauss(max(0.,gap)/2.35);
   }
   if(z<(maya?3.1:2.1)|| (y<6 && box(x,z-6.,op?4.:5.9,2.75,1.7)<0)){base=black;spec=.005;}
   if(maya && x<0 && y>16 && y<36 && z<13){
     if(box(y-26,z-5.2,3.5,.43,.43)<0)return {.16,.72,.92};
     // Fine side mark and status light above the base.
     double u=(y-18.)/3., v=(z-7.)/3.5;
     if(v>=0 && v<=1 && u>=0 && u<5){
       int letter=int(u);
       double q=u-letter;
       if(q<.88 && ((letter==0 && (q<.10||v<.10)) ||
         (letter==1 && abs(abs(q-.44)-.4*(1-v))<.06) ||
         (letter==2 && (q<.09||q>.78||abs(v-.45-abs(q-.44)*1.22)<.09)) ||
         (letter==3 && (v<.09||v>.91||abs(q-v*.88)<.075)) ||
         (letter==4 && (q<.09||q>.78||v<.10))))return {.28,.14,.05};
     }
   }
   if(z<1.4 && n.z<-.6){
     // Lower plate, skates, optical window and the model-specific controls.
     double sy=y-(maya?57.:atk?61.:59.);
     base=op&&!rgb?V{.47,.47,.51}:V{.034,.035,.04};
     if(maya){
      double hole=min(box(X-16,y-16+X*.43,10,6,3),box(x,y-94,22-abs(y-94)*.48,18,5));
      if(hole<0|| (X>12 && X<27 && abs(sy)<29 && abs(abs(sy)-X) > 3))
       base=V{.004,.004,.007};
      if(abs(hypot(X-18,sy)-7)<1.0)base={.15,.15,.17};
     }
     double skate=maya?min(hypot(x,y-88)-30,hypot(x,y-42)-36):
                  op?min(box(x,y-13,22,5.4,5),box(x,y-102,18,6.,6)):
                     min(box(x,y-15,24,7,6),box(x,y-101,24,10,9));
     if(maya){
       skate=min(box(X-15,y-13-.44*X,10.,4.3,2.5),
                 max(abs(hypot(x,y-89)-24)-3.5,93-y));
       if(abs(sy)<17 && X>12 && X<26 && hypot(X-18,sy)<7)base=black;
     }
     if(op) skate=min(skate,box(X-22,y-85,5.2,4.8,4.5));
     double sensor=box(x,sy,7,10,6.8);
     if(skate<0 || abs(sensor)<1.55)base={.84,.85,.88};
     if(sensor< -1.55)base={.025,.027,.031};
     if(box(x,sy,2.1,3.,1.5)<0)base={.006,.009,.018};
     if(hypot(x+.6,sy-1)<1)base={.13,.19,.27};
     if(box(x-(maya?0:10),y-(maya?74.:83.),5,2.5,1)<0)
      base=X<(maya?1:10)?V{.12,.12,.14}:black;
     if(atk && box(X-17,sy,2.75,3.9,2.6)<0)base=black;
     return base*(.8+.16*gauss(x/22));
   }
   if(x<0)ao*=1-.52*gauss((z-height*.52)/3.3)*curve((20.-abs(y-52.))/5);
   if(rgb || v2){
    double pattern=min({abs(remainder(x,12.)),abs(remainder(x*.5+y*.866,12.)),abs(remainder(x*.5-y*.866,12.))});
    double ribs=gauss(pattern/.64);
    base=base*(1-(rgb?.125:.018)*ribs);
    if(rgb){
     double d=hypot(x*.94,(y-90)*.88);
     glow=V{.23,.89,1.15}*(1.96*gauss(d/13.5)+.29*gauss(d/23.)+.17*gauss(hypot(x,y-35)/15.))*(1-.29*ribs)*curve(z/11);
    }
   }
 }else if(h.m==Rubber){
   base={.017,.016,.019};spec=.046;
   if(maya){
     double pos=atan2(y-wy-3.6,z-wz)*wr-1.04*sin(x/3.97*3.24);
     double d=remainder(pos,3.2);
     base=base*(1+1.4*gauss((d+.30)/.14));
     ao*=1-.84*gauss(d/.20);
   }
   ao*=.48+.52*curve((z-top(wy/len)+.4)/3.9);
 }else if(h.m==Hub){
   base=atk&&hypot(y-wy-3.6,z-wz)>8.?V{.76,.77,.78}:V{.042,.041,.051};
   if(rgb)glow={.04,.39,.52};
 }else if(h.m==Seat){base={.004,.004,.005};spec=.002;}
 else if(h.m==Cable ||h.m==Strain){base={.012,.012,.015};spec=.025;}
 else {base={.016,.016,.019};spec=.085;}
 // Large studio light sources, cool fill and a white rim.
 auto key=V{-.64,-.5,.93}.norm(),fill=V{.69,.21,.77}.norm();
 double diffuse=.44+.36*sat(n.dot(key))+.26*sat(n.dot(fill))+.078*sat(n.z);
 V refl=n*(2*n.dot(eye))-eye;
 double shine=.87*pow(sat(refl.dot(V{-.52,-.64,.59}.norm())),9)+
   1.18*pow(sat(refl.dot(V{.54,.44,.72}.norm())),13)+.32*pow(sat(refl.dot(V{-.9,.28,.26}.norm())),14);
 double fresnel=pow(1-sat(n.dot(eye)),4);
 double shadow=1;
 for(int k=0;k<12;k++){
  double a=2.4*k,r=scale*(.32+.053*k*k);
  int i=ix+int(cos(a)*r),j=iy+int(sin(a)*r);
  if(i<0||j<0||i>=W||j>=H)continue;
  auto &other=depth[j*W+i];if(other.z< -400)continue;
  V delta=other.p-h.p;double d=delta.dot(delta);
  if(d>.001)shadow-=.12*sat(n.dot(delta)/sqrt(d)-.07)/(1+d*.035);
 }
 V light=(base*diffuse+V{.93,.95,1.}*(spec*shine+(.08+.06*n.z)*fresnel))*ao+glow;
 double grain=(((ix*2654435761u)^(iy*40503u+iy*261983u))%10001)*.0001-.5;
 return light*(max(.27,shadow)*(.89+.11*curve(z/7.))*(1+.028*grain));
}
int main(int argc,char**argv){
 if(argc<6)return 1;
 model=atoi(argv[1]);maya=model<2;v2=model==1;atk=model==2;op=model>=3;rgb=model==4;
 len=maya?124.4:atk?120.6:118.2;wy=maya?22:atk?24:21;wr=10.6;wz=top(wy/len)-wr+6.0;
 double az=atof(argv[3])*pi/180,el=atof(argv[4])*pi/180;
 eye={-cos(az)*cos(el),sin(az)*cos(el),sin(el)};rightV={sin(az),cos(az),0};up=rightV.cross(eye);
 int aa=atoi(argv[2])>=320?2:1;
 W=atoi(argv[2])*aa;H=W;
 bool zoom=argc>6;
 center={0,zoom?wy:op?46.:len*.5,zoom?wz+7.:17.};
 scale=W/(zoom?46.:op?159.:139.);
 depth.resize(W*H);
 modelMouse();
 ULONG_PTR token;Gdiplus::GdiplusStartupInput input;Gdiplus::GdiplusStartup(&token,&input,nullptr);
 {
  Gdiplus::Bitmap result(W/aa,H/aa,PixelFormat32bppARGB);
  for(int y=0;y<H;y+=aa)for(int x=0;x<W;x+=aa){
   V total{};int hits=0;
   for(int j=y;j<y+aa;j++)for(int i=x;i<x+aa;i++){
    auto &h=depth[i+j*W];if(h.z< -400)continue;hits++;
    total=total+shade(h,i,j);
   }
   if(!hits)continue;
   if(x==0 || x==W-aa || y==0 || y==H-aa) return 3;
   auto srgb=[&](double v){return int(255*pow(sat(v/hits),1./2.2)+.5);};
   result.SetPixel(x/aa,y/aa,Gdiplus::Color(255*hits/aa/aa,srgb(total.x),srgb(total.y),srgb(total.z)));
  }
  CLSID png={0x557cf406,0x1a04,0x11d3,{0x9a,0x73,0x00,0x00,0xf8,0x1e,0xf3,0x2e}};
  string name=argv[5];
  if(result.Save(wstring(name.begin(),name.end()).c_str(),&png,nullptr)!=Gdiplus::Ok)return 2;
 }
 Gdiplus::GdiplusShutdown(token);
}
