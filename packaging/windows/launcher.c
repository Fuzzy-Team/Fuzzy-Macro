// Fuzzy Macro.exe, the Windows app's main program. It embeds the bundled Python from app\python.
//
// Opened with no arguments (from Explorer or a shortcut), it runs app\bootstrap.py. With arguments
// it acts as the python command: multiprocessing children and helper scripts start
// sys.executable, which is this file, so they share its name and icon in Task Manager.
//
// python312.dll is delay-loaded, so it is found in app\python after SetDllDirectoryW below.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <Python.h>
#include <wchar.h>

#define PATH_SIZE 4096

static void exit_on_error(PyStatus status, PyConfig *config) {
    if (PyStatus_Exception(status)) {
        PyConfig_Clear(config);
        Py_ExitStatusException(status);
    }
}

int wmain(int argc, wchar_t **argv) {
    static wchar_t exe[PATH_SIZE], app[PATH_SIZE], home[PATH_SIZE], bootstrap[PATH_SIZE];
    DWORD length = GetModuleFileNameW(NULL, exe, PATH_SIZE);
    if (length == 0 || length >= PATH_SIZE) {
        return 1;
    }
    // exe is ...\Fuzzy Macro\Fuzzy Macro.exe
    wcscpy_s(app, PATH_SIZE, exe);
    *wcsrchr(app, L'\\') = L'\0';
    swprintf_s(home, PATH_SIZE, L"%ls\\app\\python", app);
    swprintf_s(bootstrap, PATH_SIZE, L"%ls\\app\\bootstrap.py", app);
    SetDllDirectoryW(home);

    PyConfig config;
    PyConfig_InitPythonConfig(&config);
    exit_on_error(PyConfig_SetString(&config, &config.home, home), &config);
    exit_on_error(PyConfig_SetString(&config, &config.executable, exe), &config);
    if (argc < 2) {
        wchar_t *args[] = {exe, bootstrap};
        exit_on_error(PyConfig_SetArgv(&config, 2, args), &config);
    } else {
        exit_on_error(PyConfig_SetArgv(&config, argc, argv), &config);
    }
    exit_on_error(Py_InitializeFromConfig(&config), &config);
    PyConfig_Clear(&config);
    return Py_RunMain();
}
