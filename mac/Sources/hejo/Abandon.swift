import Foundation

/// 버려진 동작 막기(FIX_W7_1). 브레인의 cancel·finish·confirm_close 와 연결 끊김을 실행 줄·확인 창에 잇는다.
/// - cancel {task_id?}: 그 작업(없으면 모두)의 줄을 비우고 도는 동작을 멈춘다. 확인 창은 답 없이 닫는다.
/// - finish {task_id}: cancel 과 같다(성공·실패·멈춤 모두). 그다음 App 이 끝 답을 보인다.
/// - confirm_close {id}: 브레인이 그만 기다린 확인 창을 닫는다.
/// - 연결 끊김: 모두 취소, 창 닫기.
final class Abandon {
    let exec: Executor
    let confirm: ConfirmPanel
    init(exec: Executor, confirm: ConfirmPanel) { self.exec = exec; self.confirm = confirm }

    /// 처리했으면 true. finish 는 false 를 내어 App 이 이어서 보이게 한다.
    @discardableResult
    func handle(_ m: [String: Any]) -> Bool {
        let tid = m["task_id"] as? String
        switch m["type"] as? String ?? "" {
        case "cancel":
            exec.cancel(task: tid); onMain { self.confirm.close(answer: nil) }
            log("취소: \(tid ?? "모두") \(m["reason"] as? String ?? "")")
            return true
        case "finish":
            guard let t = tid, !t.isEmpty else { return false }   // task_id 없는 finish(busy 등)는 다른 작업을 건드리지 않는다
            exec.cancel(task: t); onMain { self.confirm.close(answer: nil) }
            return false
        case "confirm_close":
            let id = m["id"]
            onMain { self.confirm.close(id: id) }
            return true
        default:
            return false
        }
    }

    func disconnected() {
        exec.cancelAll(); onMain { self.confirm.close(answer: nil) }
    }

    private func onMain(_ f: @escaping () -> Void) {
        if Thread.isMainThread { f() } else { DispatchQueue.main.async(execute: f) }
    }
}
