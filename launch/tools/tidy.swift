// tidy hide <저장파일> [남길 pid...]  : 화면에 창이 있는 앱을 숨기고 순서를 저장
// tidy show <저장파일>                : 뒤에 있던 앱부터 되돌리고, 맨 앞이던 앱을 앞으로
// tidy list                           : 지금 보이는 창
import AppKit
let a=CommandLine.arguments, mode=a[1]
let keep:Set<String>=["계산기","시스템 설정","해조","hejo"]
func wins()->[(pid:Int32,name:String,r:CGRect)] {
  let l = CGWindowListCopyWindowInfo([.optionOnScreenOnly,.excludeDesktopElements], kCGNullWindowID) as! [[String:Any]]
  return l.compactMap{ w in
    guard (w["kCGWindowLayer"] as? Int)==0, (w["kCGWindowAlpha"] as? Double ?? 1)>0 else {return nil}
    return (w["kCGWindowOwnerPID"] as! Int32, w["kCGWindowOwnerName"] as? String ?? "?", CGRect(dictionaryRepresentation: w["kCGWindowBounds"] as! CFDictionary)!) }
}
func spin(_ s:Double){ RunLoop.current.run(until: Date().addingTimeInterval(s)) }
if mode=="list" { for w in wins(){ print(w.pid,w.name,Int(w.r.minX),Int(w.r.minY),Int(w.r.width),Int(w.r.height)) }; exit(0) }
if mode=="hide" {
  let skip=Set(a.dropFirst(3).compactMap{Int32($0)})
  var order:[Int32]=[]
  for w in wins() where !order.contains(w.pid) && !keep.contains(w.name) && !skip.contains(w.pid) { order.append(w.pid) }
  let front=NSWorkspace.shared.frontmostApplication?.processIdentifier ?? 0
  try! JSONSerialization.data(withJSONObject:["order":order,"front":front]).write(to:URL(fileURLWithPath:a[2]))
  for p in order { NSRunningApplication(processIdentifier:p)?.hide(); spin(0.1) }
  spin(1.0)
  func rest()->[(pid:Int32,name:String,r:CGRect)] { wins().filter{ !keep.contains($0.name) && !skip.contains($0.pid) } }
  var left=rest()
  // 다른 앱이 숨거나 모니터가 다시 붙을 때 Finder 창이 되살아나기도 한다. 남은 앱만 다시 숨긴다(최대 4번).
  for _ in 0..<4 where !left.isEmpty {
    for p in Set(left.map{$0.pid}) { if !order.contains(p) { order.append(p) }; NSRunningApplication(processIdentifier:p)?.hide(); spin(0.2) }
    try! JSONSerialization.data(withJSONObject:["order":order,"front":front]).write(to:URL(fileURLWithPath:a[2]))
    spin(1.0); left=rest()
  }
  if left.isEmpty { print("모두 숨김:",order.count,"개 앱") } else { print("남은 창:",left.map{$0.name}); exit(1) }
} else {
  let d=try! JSONSerialization.jsonObject(with:Data(contentsOf:URL(fileURLWithPath:a[2]))) as! [String:Any]
  let order=(d["order"] as! [NSNumber]).map{$0.int32Value}
  for p in order.reversed() { let r=NSRunningApplication(processIdentifier:p); r?.unhide(); spin(0.3); r?.activate(); spin(0.3) }
  if let f=d["front"] as? NSNumber { NSRunningApplication(processIdentifier:f.int32Value)?.activate(); spin(0.3) }
  print("되돌림:",order.count,"개 앱")
}
