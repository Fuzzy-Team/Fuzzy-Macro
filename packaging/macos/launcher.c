// Main executable of Fuzzy Macro.app. It embeds the bundled Python, so the app itself is the
// process macOS grants Accessibility and Screen Recording to.
//
// Opened with no arguments (from Finder or the Dock), it runs Resources/bootstrap.py. With
// arguments it acts as the python command: multiprocessing children and helper scripts start
// sys.executable, which is this file.
#include <Python.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdlib.h>
#include <string.h>

static void exit_on_error(PyStatus status, PyConfig *config) {
    if (PyStatus_Exception(status)) {
        PyConfig_Clear(config);
        Py_ExitStatusException(status);
    }
}

int main(int argc, char **argv) {
    char exe[PATH_MAX], path[PATH_MAX], contents[PATH_MAX], home[PATH_MAX], bootstrap[PATH_MAX];
    uint32_t size = sizeof(path);
    if (_NSGetExecutablePath(path, &size) != 0 || realpath(path, exe) == NULL) {
        return 1;
    }
    // exe is .../Fuzzy Macro.app/Contents/MacOS/Fuzzy Macro
    strcpy(contents, exe);
    *strrchr(contents, '/') = '\0';
    *strrchr(contents, '/') = '\0';
    snprintf(home, sizeof(home), "%s/Resources/python", contents);
    snprintf(bootstrap, sizeof(bootstrap), "%s/Resources/bootstrap.py", contents);

    PyConfig config;
    PyConfig_InitPythonConfig(&config);
    exit_on_error(PyConfig_SetBytesString(&config, &config.home, home), &config);
    exit_on_error(PyConfig_SetBytesString(&config, &config.executable, exe), &config);
    // macOS 10.x passes -psn_... when an app is opened from Finder.
    if (argc < 2 || strncmp(argv[1], "-psn_", 5) == 0) {
        char *args[] = {exe, bootstrap};
        exit_on_error(PyConfig_SetBytesArgv(&config, 2, args), &config);
    } else {
        exit_on_error(PyConfig_SetBytesArgv(&config, argc, argv), &config);
    }
    exit_on_error(Py_InitializeFromConfig(&config), &config);
    PyConfig_Clear(&config);
    return Py_RunMain();
}
