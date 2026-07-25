// Does SDL rumble our pad? — the decisive test for whether Steam/SDL GAMES can
// rumble the Wolverine, as opposed to only our own tooling.
//
// BACKGROUND (docs/SESSION_2026-07-24.md §6)
// -----------------------------------------
// Games reach haptics one of two ways on macOS:
//
//   (a) GCDeviceHaptics -> gamecontrollerd.  DEAD END: gamecontrollerd needs a
//       declared output report for GIP 0x09 and Apple's Series X descriptor has
//       none, so it never sends a rumble packet.
//   (b) SDL's own hidapi GIP driver, which BUILDS AND SENDS GIP 0x09 ITSELF and
//       does not involve gamecontrollerd at all.
//
// (b) is the interesting one, because as of v0.2.4 our dext accepts and forwards
// report 0x09 (proven: debug/rumble_hid.py). But SDL deliberately stands down on
// macOS for wired Xbox pads, per a comment in SDL_hidapi_gip.c:
//
//   "On macOS we get a shortened version of the real report and you can't write
//    output reports for wired controllers, so we'll just use the GCController
//    support instead."
//
// The second half of that is now FALSE — we write output reports to a wired
// controller through the macOS HID stack every time rumble_hid.py runs. The first
// half is TRUE (our node carries 18 data bytes; real GIP carries 32), which is why
// this may still fail even if the driver can be forced on.
//
// WHAT THIS PROGRAM ANSWERS
// ------------------------
//   1. Which SDL backend claims the pad — hidapi (GUID bus 0x03 = USB) or the
//      GameController/MFi backend (GUID bus 0x05 = Bluetooth). That single byte is
//      the discriminator, and it is why Steam logs PID 0x0b13 rather than our 0x0b12.
//   2. Whether SDL_RumbleGamepad() / SDL_RumbleGamepadTriggers() actually rumble.
//
// It links against STEAM'S OWN libSDL3.dylib via dlopen, so there is nothing to
// install and the result reflects the SDL that Steam ships. No SDL headers needed —
// the handful of ABI signatures are declared inline below.
//
// BUILD & RUN
//   cd debug
//   clang -O1 -o sdl_rumble_test sdl_rumble_test.c
//   ./sdl_rumble_test              # default: whatever SDL picks (expect MFi)
//   ./sdl_rumble_test --force-gip  # force hidapi GIP, disable MFi
//   ./sdl_rumble_test --force-gip --input   # ...and check input still works
//
// The dext must be LOADED (it is the HID node under test).

#include <dlfcn.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define SDL_INIT_JOYSTICK 0x00000200u
#define SDL_INIT_GAMEPAD  0x00002000u

typedef uint32_t SDL_JoystickID;
typedef struct { unsigned char data[16]; } SDL_GUID;

// SDL3 ABI. Verified present via `nm -gU libSDL3.dylib`.
static bool            (*p_SetHint)(const char *, const char *);
static bool            (*p_Init)(uint32_t);
static void            (*p_Quit)(void);
static const char *    (*p_GetError)(void);
static SDL_JoystickID *(*p_GetJoysticks)(int *);
static const char *    (*p_GetJoystickNameForID)(SDL_JoystickID);
static const char *    (*p_GetJoystickPathForID)(SDL_JoystickID);
static uint16_t        (*p_GetJoystickVendorForID)(SDL_JoystickID);
static uint16_t        (*p_GetJoystickProductForID)(SDL_JoystickID);
static SDL_GUID        (*p_GetJoystickGUIDForID)(SDL_JoystickID);
static bool            (*p_IsGamepad)(SDL_JoystickID);
static void *          (*p_OpenGamepad)(SDL_JoystickID);
static const char *    (*p_GetGamepadName)(void *);
static bool            (*p_RumbleGamepad)(void *, uint16_t, uint16_t, uint32_t);
static bool            (*p_RumbleGamepadTriggers)(void *, uint16_t, uint16_t, uint32_t);
static bool            (*p_GetGamepadButton)(void *, int);
static int16_t         (*p_GetGamepadAxis)(void *, int);
static void            (*p_UpdateGamepads)(void);
static void            (*p_PumpEvents)(void);

// SDL3 gamepad enums (SDL_gamepad.h). Only the ones we report on.
static const char *kButtons[] = {
    "A(south)", "B(east)", "X(west)", "Y(north)", "Back/View", "Guide/Xbox",
    "Start/Menu", "L3", "R3", "LB", "RB", "DpadUp", "DpadDown", "DpadLeft",
    "DpadRight", "Misc1(Share)",
};
#define NBUTTONS ((int)(sizeof(kButtons)/sizeof(kButtons[0])))

static const char *kAxes[] = { "LX", "LY", "RX", "RY", "LT", "RT" };
#define NAXES ((int)(sizeof(kAxes)/sizeof(kAxes[0])))

static const char *kSteamSDL =
    "/Users/manuelvelazco/Library/Application Support/Steam/Steam.AppBundle/"
    "Steam/Contents/MacOS/libSDL3.dylib";

#define BIND(sym)                                                              \
    do {                                                                       \
        p_##sym = dlsym(h, "SDL_" #sym);                                        \
        if (!p_##sym) { fprintf(stderr, "missing SDL_" #sym "\n"); return 1; }  \
    } while (0)

static const char *bus_name(unsigned bus)
{
    switch (bus) {
    case 0x03: return "USB  -> SDL's hidapi driver claimed it (GIP path!)";
    case 0x05: return "BLUETOOTH -> GameController/MFi backend (no GIP, no rumble)";
    case 0x00: return "unknown/virtual";
    default:   return "other";
    }
}

int main(int argc, char **argv)
{
    bool force_gip = false, do_input = false;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--force-gip")) force_gip = true;
        if (!strcmp(argv[i], "--input"))     do_input = true;
    }

    const char *path = getenv("STEAM_SDL_PATH");
    if (!path) path = kSteamSDL;

    void *h = dlopen(path, RTLD_LAZY);
    if (!h) { fprintf(stderr, "dlopen failed: %s\n", dlerror()); return 1; }

    BIND(SetHint); BIND(Init); BIND(Quit); BIND(GetError);
    BIND(GetJoysticks); BIND(GetJoystickNameForID); BIND(GetJoystickPathForID);
    BIND(GetJoystickVendorForID); BIND(GetJoystickProductForID);
    BIND(GetJoystickGUIDForID); BIND(IsGamepad); BIND(OpenGamepad);
    BIND(GetGamepadName); BIND(RumbleGamepad); BIND(RumbleGamepadTriggers);
    BIND(GetGamepadButton); BIND(GetGamepadAxis); BIND(UpdateGamepads);
    BIND(PumpEvents);

    printf("SDL: %s\n", path);

    if (force_gip) {
        // Hint names taken from `strings libSDL3.dylib | grep SDL_JOYSTICK_HIDAPI`,
        // so they match the exact SDL this Steam ships rather than a guess.
        printf("\nforcing the hidapi GIP path:\n");
        struct { const char *k, *v; } hints[] = {
            { "SDL_JOYSTICK_HIDAPI",          "1" },
            { "SDL_JOYSTICK_HIDAPI_GIP",      "1" },
            { "SDL_JOYSTICK_HIDAPI_XBOX",     "1" },
            { "SDL_JOYSTICK_HIDAPI_XBOX_ONE", "1" },
            { "SDL_JOYSTICK_MFI",             "0" },  // disable GameController backend
        };
        for (unsigned i = 0; i < sizeof(hints)/sizeof(hints[0]); i++) {
            bool ok = p_SetHint(hints[i].k, hints[i].v);
            printf("  %-32s = %-3s %s\n", hints[i].k, hints[i].v, ok ? "ok" : "REJECTED");
        }
    } else {
        printf("\nno hints set — showing SDL's default choice.\n");
    }

    if (!p_Init(SDL_INIT_JOYSTICK | SDL_INIT_GAMEPAD)) {
        fprintf(stderr, "SDL_Init failed: %s\n", p_GetError());
        return 1;
    }
    sleep(1);  // let hidapi/MFi enumeration settle

    int n = 0;
    SDL_JoystickID *ids = p_GetJoysticks(&n);
    printf("\n%d joystick(s) detected\n", n);
    if (n == 0) {
        printf("\n  Nothing detected. If --force-gip was used, disabling MFi without\n"
               "  the GIP driver picking the pad up is itself the answer: SDL's macOS\n"
               "  stand-down is a hard guard, not something a hint can override.\n");
        p_Quit();
        return 2;
    }

    SDL_JoystickID target = 0;
    for (int i = 0; i < n; i++) {
        SDL_JoystickID id = ids[i];
        uint16_t vid = p_GetJoystickVendorForID(id);
        uint16_t pid = p_GetJoystickProductForID(id);
        const char *nm = p_GetJoystickNameForID(id);
        const char *pth = p_GetJoystickPathForID(id);
        SDL_GUID g = p_GetJoystickGUIDForID(id);
        unsigned bus = (unsigned)g.data[0] | ((unsigned)g.data[1] << 8);

        printf("\n  [%d] %s\n", i, nm ? nm : "(no name)");
        printf("      vid:pid   %04x:%04x\n", vid, pid);
        printf("      path      %s\n", pth ? pth : "(none — typical of the MFi backend)");
        printf("      GUID      ");
        for (int b = 0; b < 16; b++) printf("%02x", g.data[b]);
        printf("\n      bus 0x%02x  %s\n", bus, bus_name(bus));
        printf("      gamepad   %s\n", p_IsGamepad(id) ? "yes" : "no");

        if (vid == 0x045E && (pid == 0x0B12 || pid == 0x0B13)) target = id;
    }

    if (!target) {
        printf("\n  Our pad (045e:0b12 or 0b13) was not among them.\n");
        p_Quit();
        return 2;
    }

    printf("\n--- rumble attempt on 045e:%04x ---\n", p_GetJoystickProductForID(target));
    void *gp = p_OpenGamepad(target);
    if (!gp) {
        printf("SDL_OpenGamepad failed: %s\n", p_GetError());
        p_Quit();
        return 1;
    }
    printf("opened as: %s\n", p_GetGamepadName(gp));

    printf("\nSDL_RumbleGamepad(low=0x8000, high=0x8000, 1500ms) ... ");
    fflush(stdout);
    bool r1 = p_RumbleGamepad(gp, 0x8000, 0x8000, 1500);
    printf("%s\n", r1 ? "returned TRUE" : "returned FALSE");
    if (!r1) printf("   SDL_GetError: %s\n", p_GetError());
    sleep(2);

    printf("SDL_RumbleGamepadTriggers(l=0x8000, r=0x8000, 1500ms) ... ");
    fflush(stdout);
    bool r2 = p_RumbleGamepadTriggers(gp, 0x8000, 0x8000, 1500);
    printf("%s\n", r2 ? "returned TRUE" : "returned FALSE");
    if (!r2) printf("   SDL_GetError: %s\n", p_GetError());
    sleep(2);

    if (do_input) {
        // THE REAL RISK OF THIS APPROACH. SDL's own comment says that on macOS it
        // "gets a shortened version of the real report" — our node carries 18 data
        // bytes where real GIP carries 32. If SDL's GIP parser assumes 32, input
        // will be wrong or dead, and trading working input for rumble is a bad deal.
        printf("\n--- INPUT TEST (18s) ---\n");
        printf("Press every face button, both shoulders, both sticks, both triggers,\n");
        printf("the d-pad, and Share. Take your time — nothing is timed against you.\n\n");

        bool seen[NBUTTONS];
        int16_t amin[NAXES], amax[NAXES];
        for (int i = 0; i < NBUTTONS; i++) seen[i] = false;
        for (int i = 0; i < NAXES; i++) { amin[i] = 0; amax[i] = 0; }

        for (int tick = 0; tick < 360; tick++) {   // 360 * 50ms = 18s
            p_PumpEvents();
            p_UpdateGamepads();
            for (int b = 0; b < NBUTTONS; b++) {
                if (p_GetGamepadButton(gp, b) && !seen[b]) {
                    seen[b] = true;
                    printf("  button: %s\n", kButtons[b]);
                    fflush(stdout);
                }
            }
            for (int a = 0; a < NAXES; a++) {
                int16_t v = p_GetGamepadAxis(gp, a);
                if (v < amin[a]) amin[a] = v;
                if (v > amax[a]) amax[a] = v;
            }
            usleep(50000);
        }

        int nseen = 0;
        for (int i = 0; i < NBUTTONS; i++) if (seen[i]) nseen++;
        printf("\n  buttons seen: %d/%d\n", nseen, NBUTTONS);
        for (int i = 0; i < NBUTTONS; i++)
            if (!seen[i]) printf("    NOT seen: %s\n", kButtons[i]);
        printf("\n  axis travel (0 both ways = never moved):\n");
        for (int a = 0; a < NAXES; a++)
            printf("    %-3s min %+6d  max %+6d%s\n", kAxes[a], amin[a], amax[a],
                   (amin[a] == 0 && amax[a] == 0) ? "   <-- DEAD" : "");

        printf("\n  Verdict: if buttons and axes all registered, SDL's GIP driver\n");
        printf("  parses our 18-byte reports correctly and the MFi stand-down is\n");
        printf("  simply unnecessary. If input is dead or scrambled, rumble via this\n");
        printf("  route costs working input — do NOT ship it.\n");
    }

    printf("\n=== READ THIS BEFORE TRUSTING THE RETURN VALUES ===\n");
    printf("A TRUE return only means SDL accepted the call. It does NOT mean the pad\n");
    printf("moved. Two things must both be checked:\n\n");
    printf("  1. Did you FEEL it?\n");
    printf("  2. Did a 0x09 packet reach the dext? Run:\n");
    printf("       /usr/bin/log show --last 2m --info --debug --style compact \\\n");
    printf("         --predicate 'eventMessage BEGINSWITH \"openwolverine:\"' | grep id=0x09\n\n");
    printf("  felt + log line   -> SDL games CAN rumble this pad. Big result.\n");
    printf("  no log line       -> SDL never sent GIP 0x09; it is on the MFi path\n");
    printf("                       (check bus 0x05 above) and its macOS stand-down\n");
    printf("                       cannot be overridden by hints.\n");
    printf("  log line, no feel -> SDL sent something, payload or framing is wrong.\n");

    p_Quit();
    return 0;
}
