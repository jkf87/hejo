namespace OsdWin;

/// 키 이름 → 가상 키 코드. 이름은 소문자로 본다. 맥 이름(cmd·option·return)도 받는다: cmd 는 ctrl, option 은 alt.
static class KeyNames
{
    static readonly Dictionary<string, int> T = Build();
    static Dictionary<string, int> Build()
    {
        var t = new Dictionary<string, int>
        {
            ["return"] = 0x0D, ["enter"] = 0x0D, ["kp_enter"] = 0x0D, ["tab"] = 0x09, ["space"] = 0x20,
            ["backspace"] = 0x08, ["delete"] = 0x2E, ["del"] = 0x2E, ["forwarddelete"] = 0x2E, ["insert"] = 0x2D,
            ["escape"] = 0x1B, ["esc"] = 0x1B,
            ["shift"] = 0xA0, ["ctrl"] = 0xA2, ["control"] = 0xA2, ["cmd"] = 0xA2, ["command"] = 0xA2,
            ["alt"] = 0xA4, ["option"] = 0xA4, ["win"] = 0x5B, ["windows"] = 0x5B, ["super"] = 0x5B, ["meta"] = 0x5B,
            ["right_shift"] = 0xA1, ["right_control"] = 0xA3, ["right_alt"] = 0xA5, ["capslock"] = 0x14,
            ["home"] = 0x24, ["end"] = 0x23, ["pageup"] = 0x21, ["pagedown"] = 0x22,
            ["left"] = 0x25, ["up"] = 0x26, ["right"] = 0x27, ["down"] = 0x28,
            ["kp_plus"] = 0x6B, ["kp_minus"] = 0x6D, ["kp_multiply"] = 0x6A, ["kp_divide"] = 0x6F, ["kp_decimal"] = 0x6E,
            ["=" ] = 0xBB, ["equal"] = 0xBB, ["plus"] = 0xBB, ["-"] = 0xBD, ["minus"] = 0xBD, [","] = 0xBC, ["."] = 0xBE,
            ["/"] = 0xBF, [";"] = 0xBA, ["'"] = 0xDE, ["["] = 0xDB, ["]"] = 0xDD, ["\\"] = 0xDC, ["`"] = 0xC0,
            ["menu"] = 0x5D, ["apps"] = 0x5D, ["printscreen"] = 0x2C, ["hangul"] = 0x15, ["hanja"] = 0x19,
        };
        for (char c = 'a'; c <= 'z'; c++) t[c.ToString()] = c - 'a' + 0x41;
        for (char c = '0'; c <= '9'; c++) t[c.ToString()] = c - '0' + 0x30;
        for (int i = 1; i <= 24; i++) t["f" + i] = 0x70 + i - 1;
        for (int i = 0; i <= 9; i++) t["kp_" + i] = 0x60 + i;
        return t;
    }

    public static int? Vk(string name) => T.TryGetValue((name ?? "").ToLowerInvariant(), out int v) ? v : null;

    public static bool IsModifier(int vk) => vk is 0xA0 or 0xA1 or 0xA2 or 0xA3 or 0xA4 or 0xA5 or 0x5B or 0x5C or 0x10 or 0x11 or 0x12;

    /// 확장 키 표시가 필요한 키(화살표·홈·끝·삽입·삭제·페이지·오른쪽 ctrl/alt·윈도 키·앱 키).
    public static bool Extended(int vk) => vk is 0x21 or 0x22 or 0x23 or 0x24 or 0x25 or 0x26 or 0x27 or 0x28
        or 0x2D or 0x2E or 0xA3 or 0xA5 or 0x5B or 0x5C or 0x5D or 0x6F or 0x2C;
}
