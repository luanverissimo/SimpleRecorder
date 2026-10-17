#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <audioclient.h>
#include <audioclientactivationparams.h>
#include <audiopolicy.h>
#include <mmdeviceapi.h>
#include <ks.h>
#include <ksmedia.h>
#include <wrl/implements.h>
#include <wrl/client.h>
#include <fstream>
#include <string>
#include <mutex>
#include <condition_variable>
#include <chrono>
#include <thread>
#include <algorithm>
#include <cmath>
#include <cstring>
#include <cstdio>
#include <cstdlib>
#include <cstdint>
using Microsoft::WRL::ComPtr;
static void log(const std::wstring& path, const std::string& line){std::ofstream f(path,std::ios::app);f<<line<<"\n";}
static std::string err(HRESULT h){char b[32];sprintf_s(b,"0x%08X",(unsigned)h);return b;}
class Handler final:public Microsoft::WRL::RuntimeClass<Microsoft::WRL::RuntimeClassFlags<Microsoft::WRL::ClassicCom>,IActivateAudioInterfaceCompletionHandler,Microsoft::WRL::FtmBase>{
public:
 std::mutex m;std::condition_variable cv;bool done=false;HRESULT hr=E_FAIL;ComPtr<IAudioClient> client;
 STDMETHOD(ActivateCompleted)(IActivateAudioInterfaceAsyncOperation* op) override{
  HRESULT h=E_FAIL;ComPtr<IUnknown> unk;HRESULT r=op->GetActivateResult(&h,&unk);
  {std::lock_guard<std::mutex> lock(m);hr=FAILED(r)?r:h;if(SUCCEEDED(hr))hr=unk.As(&client);done=true;}
  cv.notify_all();return S_OK;
 }
};
#pragma pack(push,1)
struct Header{char riff[4];uint32_t size;char wave[4];char fmt[4];uint32_t fmtSize;uint16_t type;uint16_t channels;uint32_t rate;uint32_t bytesPerSec;uint16_t align;uint16_t bits;char data[4];uint32_t dataSize;};
#pragma pack(pop)
int wmain(int argc,wchar_t** argv){
 if(argc<9)return 2;
 DWORD pid=wcstoul(argv[1],nullptr,10);
 std::wstring output=argv[2],status=argv[3],commands=argv[4],level=argv[8];
 int rate=_wtoi(argv[5]),bits=_wtoi(argv[6]);float gain=(float)_wtof(argv[7]);
 if(!pid||rate<8000||rate>384000||(bits!=16&&bits!=24&&bits!=32)){log(status,"ERROR:Invalid arguments");return 2;}
 HRESULT hr=CoInitializeEx(nullptr,COINIT_MULTITHREADED);
 if(FAILED(hr)){log(status,"ERROR:COM "+err(hr));return 3;}
 AUDIOCLIENT_ACTIVATION_PARAMS params{};
 params.ActivationType=AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK;
 params.ProcessLoopbackParams.TargetProcessId=pid;
 params.ProcessLoopbackParams.ProcessLoopbackMode=PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE;
 PROPVARIANT prop{};prop.vt=VT_BLOB;prop.blob.cbSize=sizeof(params);prop.blob.pBlobData=(BYTE*)&params;
 auto handler=Microsoft::WRL::Make<Handler>();
 ComPtr<IActivateAudioInterfaceAsyncOperation> op;
 hr=ActivateAudioInterfaceAsync(VIRTUAL_AUDIO_DEVICE_PROCESS_LOOPBACK,__uuidof(IAudioClient),&prop,handler.Get(),&op);
 if(FAILED(hr)){log(status,"ERROR:Process loopback activation "+err(hr));CoUninitialize();return 4;}
 {std::unique_lock<std::mutex> lock(handler->m);if(!handler->cv.wait_for(lock,std::chrono::seconds(12),[&]{return handler->done;})){log(status,"ERROR:Activation timeout");CoUninitialize();return 5;}}
 if(FAILED(handler->hr)){log(status,"ERROR:Process capture unavailable "+err(handler->hr));CoUninitialize();return 6;}
 ComPtr<IAudioClient> client=handler->client;
 WAVEFORMATEX* mix=nullptr;hr=client->GetMixFormat(&mix);
 if(FAILED(hr)||!mix){log(status,"ERROR:Audio mix format "+err(hr));CoUninitialize();return 7;}
 int srcRate=mix->nSamplesPerSec,srcCh=mix->nChannels,srcBits=mix->wBitsPerSample;
 bool floating=mix->wFormatTag==WAVE_FORMAT_IEEE_FLOAT;
 if(mix->wFormatTag==WAVE_FORMAT_EXTENSIBLE&&mix->cbSize>=22)
  floating=IsEqualGUID(((WAVEFORMATEXTENSIBLE*)mix)->SubFormat,KSDATAFORMAT_SUBTYPE_IEEE_FLOAT);
 if(srcCh<1||srcCh>8||(srcBits!=16&&srcBits!=32)){log(status,"ERROR:Unsupported Windows mix format");CoTaskMemFree(mix);CoUninitialize();return 8;}
 if(rate!=srcRate){log(status,"ERROR:Windows audio engine is "+std::to_string(srcRate)+" Hz. Select this sample rate.");CoTaskMemFree(mix);CoUninitialize();return 9;}
 hr=client->Initialize(AUDCLNT_SHAREMODE_SHARED,0,10000000,0,mix,nullptr);
 CoTaskMemFree(mix);
 if(FAILED(hr)){log(status,"ERROR:Initialize "+err(hr));CoUninitialize();return 10;}
 ComPtr<IAudioCaptureClient> capture;
 hr=client->GetService(__uuidof(IAudioCaptureClient),(void**)capture.GetAddressOf());
 if(FAILED(hr)){log(status,"ERROR:Capture service "+err(hr));CoUninitialize();return 11;}
 std::ofstream wav(output,std::ios::binary|std::ios::trunc);
 if(!wav){log(status,"ERROR:Cannot open destination");CoUninitialize();return 12;}
 Header head{};memcpy(head.riff,"RIFF",4);memcpy(head.wave,"WAVE",4);memcpy(head.fmt,"fmt ",4);memcpy(head.data,"data",4);
 head.fmtSize=16;head.type=bits==32?3:1;head.channels=2;head.rate=rate;head.bits=bits;head.align=2*bits/8;head.bytesPerSec=rate*head.align;
 wav.write((char*)&head,sizeof(head));
 hr=client->Start();if(FAILED(hr)){log(status,"ERROR:Start "+err(hr));CoUninitialize();return 13;}
 log(status,"READY");
 std::streamoff offset=0;bool paused=false,stop=false,failed=false;uint64_t written=0;
 auto last=std::chrono::steady_clock::now();
 while(!stop){
  {std::ifstream file(commands);if(file){file.seekg(offset);std::string line;while(std::getline(file,line)){if(line=="STOP")stop=true;else if(line=="PAUSE")paused=true;else if(line=="RESUME")paused=false;}file.clear();file.seekg(0,std::ios::end);offset=file.tellg();}}
  UINT32 packets=0;hr=capture->GetNextPacketSize(&packets);
  if(FAILED(hr)){log(status,"ERROR:Packet "+err(hr));failed=true;break;}
  while(packets){
   BYTE* data=nullptr;UINT32 frames=0;DWORD flags=0;
   hr=capture->GetBuffer(&data,&frames,&flags,nullptr,nullptr);
   if(FAILED(hr)){log(status,"ERROR:Buffer "+err(hr));failed=true;stop=true;break;}
   float peak=0;
   if(!paused){
    for(UINT32 i=0;i<frames;i++)for(int channel=0;channel<2;channel++){
     int ch=std::min(channel,srcCh-1);float sample=0;
     if(!(flags&AUDCLNT_BUFFERFLAGS_SILENT)&&data){
      BYTE* p=data+((size_t)i*srcCh+ch)*(srcBits/8);
      if(floating&&srcBits==32)memcpy(&sample,p,4);
      else if(srcBits==16){int16_t v;memcpy(&v,p,2);sample=v/32768.f;}
      else {int32_t v;memcpy(&v,p,4);sample=v/2147483648.f;}
     }
     peak=std::max(peak,std::abs(sample));float value=sample*gain;
     if(bits==32){wav.write((char*)&value,4);written+=4;}
     else if(bits==24){int32_t v=(int32_t)(std::clamp(value,-1.f,1.f)*8388607.f);wav.put((char)v);wav.put((char)(v>>8));wav.put((char)(v>>16));written+=3;}
     else {int16_t v=(int16_t)(std::clamp(value,-1.f,1.f)*32767.f);wav.put((char)v);wav.put((char)(v>>8));written+=2;}
    }
    auto now=std::chrono::steady_clock::now();
    if(now-last>std::chrono::milliseconds(120)){std::ofstream m(level,std::ios::trunc);m<<peak;last=now;}
   }
   capture->ReleaseBuffer(frames);
   hr=capture->GetNextPacketSize(&packets);
   if(FAILED(hr)){log(status,"ERROR:Next packet "+err(hr));failed=true;stop=true;break;}
  }
  std::this_thread::sleep_for(std::chrono::milliseconds(12));
 }
 client->Stop();
 if(written>0xFFFFFF00ull){log(status,"ERROR:WAV file exceeds 4GB");failed=true;}
 head.dataSize=(uint32_t)std::min<uint64_t>(written,0xFFFFFFFF);head.size=head.dataSize+sizeof(head)-8;
 wav.seekp(0);wav.write((char*)&head,sizeof(head));wav.close();DeleteFileW(level.c_str());
 if(!failed)log(status,"DONE");
 CoUninitialize();return failed?14:0;
}