/* LimitDial.exe: menjalankan app\widget.py dengan Python yang ikut terpasang, tanpa jendela konsol. */
#include <windows.h>
#include <stdint.h>
typedef int (*PyMain)(int, wchar_t **);
typedef void (*Handler)(const wchar_t *, const wchar_t *, const wchar_t *, unsigned, uintptr_t);
static void ignore(const wchar_t *a, const wchar_t *b, const wchar_t *c, unsigned d, uintptr_t e) {}
int WINAPI wWinMain(HINSTANCE a, HINSTANCE b, PWSTR c, int d) {
    static wchar_t dir[MAX_PATH], script[MAX_PATH + 32], exe[MAX_PATH];
    /* aplikasi jendela: jangan warisi konsol/pipa dari pemanggil, Python gagal menyala kalau handle-nya rusak */
    SetStdHandle(STD_INPUT_HANDLE, NULL); SetStdHandle(STD_OUTPUT_HANDLE, NULL); SetStdHandle(STD_ERROR_HANDLE, NULL);
    GetModuleFileNameW(NULL, exe, MAX_PATH);
    lstrcpyW(dir, exe);
    for (int i = lstrlenW(dir); i > 0; i--) if (dir[i] == L'\\') { dir[i] = 0; break; }
    SetCurrentDirectoryW(dir);
    lstrcpyW(script, dir); lstrcatW(script, L"\\python312.dll");
    HMODULE py = LoadLibraryExW(script, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
    PyMain run = py ? (PyMain)(void *)GetProcAddress(py, "Py_Main") : NULL;
    if (!run) {
        MessageBoxW(NULL, L"Some files are missing. Please run the LimitDial installer again.", L"LimitDial", MB_ICONERROR);
        return 1;
    }
    /* runtime C milik Python bisa mewarisi stdin/stdout rusak; tutup supaya Python menganggapnya tidak ada */
    HMODULE crt = GetModuleHandleW(L"ucrtbase.dll");
    Handler (*set)(Handler) = crt ? (void *)GetProcAddress(crt, "_set_invalid_parameter_handler") : NULL;
    int (*shut)(int) = crt ? (void *)GetProcAddress(crt, "_close") : NULL;
    if (set && shut) { Handler old = set(ignore); for (int fd = 0; fd < 3; fd++) shut(fd); set(old); }
    lstrcpyW(script, dir); lstrcatW(script, L"\\app\\widget.py");
    wchar_t *argv[] = {exe, script, NULL};
    return run(2, argv);
}
