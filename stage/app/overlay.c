#define UNICODE
#define _UNICODE
#include <windows.h>
#include <stdio.h>
#include <wchar.h>
static HWND panel;
static volatile LONG action,level,lastPoll;
static int stage,scale,position,width,height;
static ULONGLONG started;
static const WCHAR *labels[]={L"",L"Opening mic",L"Listening",L"Transcribing",L"Inserted",L"Review in Scribe",L"Cancelled",L"Mic unavailable",L"Mic interrupted",L"Unsupported field",L"Shortcuts paused",L"Shortcuts on",L"Saved for review",L"Preview",L"Open Scribe to retry"};
static int px(int n){return MulDiv(n,scale,100);}
static void text(HDC dc,int x,int y,int size,int bold,COLORREF color,const WCHAR *s){
 HFONT font=CreateFontW(-px(size),0,0,0,bold,0,0,0,DEFAULT_CHARSET,0,0,CLEARTYPE_QUALITY,0,L"Segoe UI");
 HGDIOBJ old=SelectObject(dc,font);SetTextColor(dc,color);TextOutW(dc,px(x),px(y),s,(int)wcslen(s));SelectObject(dc,old);DeleteObject(font);
}
static void paint(HWND w){
 PAINTSTRUCT ps;HDC out=BeginPaint(w,&ps),dc=CreateCompatibleDC(out);
 HBITMAP bmp=CreateCompatibleBitmap(out,width,height);HGDIOBJ prev=SelectObject(dc,bmp);
 RECT r={0,0,width,height};HBRUSH base=CreateSolidBrush(RGB(18,18,20));FillRect(dc,&r,base);DeleteObject(base);
 SetBkMode(dc,TRANSPARENT);
 HGDIOBJ pen=SelectObject(dc,GetStockObject(NULL_PEN));
 if(stage==2){
  HPEN mark=CreatePen(PS_SOLID,max(1,px(1)),RGB(245,245,247));HGDIOBJ old=SelectObject(dc,mark);
  MoveToEx(dc,px(12),px(12),NULL);LineTo(dc,px(21),px(21));
  MoveToEx(dc,px(21),px(12),NULL);LineTo(dc,px(12),px(21));
  MoveToEx(dc,px(111),px(18),NULL);LineTo(dc,px(116),px(23));LineTo(dc,px(125),px(11));
  SelectObject(dc,old);DeleteObject(mark);
  HBRUSH bars=CreateSolidBrush(RGB(77,163,255));old=SelectObject(dc,bars);
  static const int env[]={3,5,8,11,13,11,8,5,3};
  int n=9,bw=3,gap=3,barsW=n*bw+(n-1)*gap,x0=(132-barsW)/2;
  for(int i=0;i<n;i++){
   int h=2;
   if(level>2)h=2+level*env[i]/32;
   if(h>12)h=12;
   int x=x0+i*(bw+gap);
   RoundRect(dc,px(x),px(16-h),px(x+bw),px(16+h),px(3),px(3));
  }
  SelectObject(dc,old);DeleteObject(bars);
 }
 SelectObject(dc,pen);BitBlt(out,0,0,width,height,dc,0,0,SRCCOPY);SelectObject(dc,prev);DeleteObject(bmp);DeleteDC(dc);EndPaint(w,&ps);
}
static LRESULT CALLBACK proc(HWND w,UINT msg,WPARAM a,LPARAM b){
 switch(msg){
 case WM_MOUSEACTIVATE:return MA_NOACTIVATE;
 case WM_ERASEBKGND:return 1;
 case WM_PAINT:paint(w);return 0;
 case WM_LBUTTONUP:
  if(stage==2){int x=LOWORD(b);if(x<=px(36))InterlockedExchange(&action,2);else if(x>=px(96))InterlockedExchange(&action,1);}
  return 0;
 case WM_TIMER:
  if(stage==2){
   if((DWORD)(GetTickCount()-(DWORD)InterlockedCompareExchange(&lastPoll,0,0))>7200){
    SendMessageW(w,WM_APP+3,8,MAKELPARAM(position,MulDiv(scale,96,GetDpiForWindow(w))));
   }else InvalidateRect(w,NULL,FALSE);
  }
  else {ShowWindow(w,SW_HIDE);KillTimer(w,1);}
  return 0;
 case WM_APP+4:return stage;
 case WM_APP+5:InterlockedExchange(&action,(LONG)a);return 1;
 case WM_APP+3:{
  int next=(int)a;if(next<0||next>=15)return 0;
  KillTimer(w,1);stage=next;
  if(stage!=2){ShowWindow(w,SW_HIDE);return stage?1:0;}
  InterlockedExchange(&action,0);InterlockedExchange(&level,0);
  position=LOWORD(b);int ratio=HIWORD(b);
  MONITORINFO mi={sizeof(mi)};
  GetMonitorInfoW(MonitorFromWindow(GetForegroundWindow(),MONITOR_DEFAULTTOPRIMARY),&mi);
  RECT r=mi.rcWork;
  scale=MulDiv(ratio,GetDpiForWindow(w),96);
  width=px(132);height=px(33);
  int x=position==2?r.right-width-px(24):(r.left+r.right-width)/2;
  int y=position==1?r.top+px(24):r.bottom-height-px(24);
  SetWindowTextW(w,labels[stage]);
  SetWindowRgn(w,CreateRoundRectRgn(0,0,width+1,height+1,height,height),FALSE);
  SetWindowPos(w,HWND_TOPMOST,x,y,width,height,SWP_NOACTIVATE|SWP_SHOWWINDOW);
  started=GetTickCount64();InterlockedExchange(&lastPoll,(LONG)GetTickCount());SetTimer(w,1,50,NULL);
  InvalidateRect(w,NULL,FALSE);UpdateWindow(w);return 1;
 }
 case WM_CLOSE:return 0;
 }
 return DefWindowProcW(w,msg,a,b);
}
static DWORD WINAPI loop(void *signal){
 WNDCLASSW wc={0};wc.lpfnWndProc=proc;wc.hInstance=GetModuleHandle(NULL);wc.lpszClassName=L"NovaVoiceOverlay13";wc.hCursor=LoadCursor(NULL,IDC_ARROW);
 RegisterClassW(&wc);
 panel=CreateWindowExW(WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW|WS_EX_TOPMOST,wc.lpszClassName,L"",WS_POPUP,0,0,0,0,NULL,NULL,wc.hInstance,NULL);
 SetEvent((HANDLE)signal);MSG m;
 while(GetMessage(&m,NULL,0,0)>0){TranslateMessage(&m);DispatchMessage(&m);}return 0;
}
int overlay_init(void){
 HANDLE e=CreateEvent(NULL,TRUE,FALSE,NULL);HANDLE t=CreateThread(NULL,0,loop,e,0,NULL);
 if(!t)return 0;WaitForSingleObject(e,INFINITE);CloseHandle(t);CloseHandle(e);return panel!=NULL;
}
int overlay_show(int status,int pos,int size){
 return (int)SendMessageW(panel,WM_APP+3,status,MAKELPARAM(pos,size));
}
int overlay_poll(int volume){
 InterlockedExchange(&lastPoll,(LONG)GetTickCount());InterlockedExchange(&level,min(100,max(0,volume)));return (int)InterlockedExchange(&action,0);
}

int overlay_state(void){return panel?(int)SendMessageW(panel,WM_APP+4,0,0):-1;}
int overlay_visible(void){return panel&&IsWindowVisible(panel);}
int overlay_width(void){RECT r={0};return panel&&GetWindowRect(panel,&r)?r.right-r.left:0;}
int overlay_test_click(int kind){
 if(kind<1||kind>2||!panel)return 0;
 return (int)SendMessageW(panel,WM_LBUTTONUP,0,MAKELPARAM(px(kind==1?117:16),px(16)));
}
