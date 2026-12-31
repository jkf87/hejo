// 지정한 모니터에 회색 빈 창을 띄우고 활성으로 만든다. blank <x> <y> <초> (전역 좌표, 왼쪽 위 원점)
import AppKit
let a=CommandLine.arguments; let p=CGPoint(x:Double(a[1])!,y:Double(a[2])!), sec=Double(a[3])!
let app=NSApplication.shared; app.setActivationPolicy(.regular)
let H=NSScreen.screens[0].frame.height
guard let s=NSScreen.screens.first(where:{ $0.frame.contains(CGPoint(x:p.x,y:H-p.y)) }) else { print("모니터 없음"); exit(1) }
let w=NSWindow(contentRect:s.visibleFrame,styleMask:[.titled],backing:.buffered,defer:false,screen:s)
w.title="해조 시험 바탕"; w.backgroundColor = .darkGray; w.setFrame(s.visibleFrame,display:true)
w.makeKeyAndOrderFront(nil); app.activate(ignoringOtherApps:true)
print("바탕:",s.localizedName,s.frame); fflush(stdout)
DispatchQueue.main.asyncAfter(deadline:.now()+sec){ exit(0) }
app.run()
