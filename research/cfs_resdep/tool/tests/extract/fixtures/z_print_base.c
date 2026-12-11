/* (z) the member-extent assumption and a callee that converts the address it receives to an integer
 * (design.md 5). Module one of a build with z_print_callee.c; VARIANT picks the call. Only an integer that is
 * used as nothing but a formatted argument of a printing function of the model (CFE_EVS_SendEvent in
 * apis_fixture.json) touches no memory: 1 (printed), 2 (printed after a cast) keep the summary complete; the
 * assumption is applied and the call through the table is bound and pinned. Any other use of the integer
 * keeps "converted to an integer": 3 (also compared), 4 (passed as the event ID, before the format),
 * 5 (formatted into a buffer by snprintf, which is not a printing function), 6 (stepped back by arithmetic
 * and printed): not applied, not bound. The format decides too: 7 (%n writes through the value), 8 (%s reads
 * through it), 9 (a format that is not a constant), 13 (a positional argument), 14 (no conversion for the
 * value), 15 (%m, which is not a conversion of C and takes no argument, before the value: the conversions
 * after it are not matched to their arguments), 16 (an argument of another kind than its conversion before
 * the value: a double for %n): not applied, not bound, the refusal is recorded; 17 (a double formatted by %f
 * before the value): applied, bound; 18 (a __float128 for %Lf before the value: a long double conversion takes
 * only the target's long double, and a __float128 is passed in another way): not applied, not bound, the
 * refusal is recorded; 19 (a long double for %Lf before the value): applied, bound;
 * 10 (an integer conversion after a width argument), 12 (printed by a function of the callee's module that
 * the callee passes the address to: the conversion's site is recorded at the call): applied, bound. 11: the callee's module
 * (z_print_shadow.c) has a function of its own with the name of the printing function, which uses the value
 * as an address: not taken as the model's printing function, not applied. */
#include "cfe_stub.h"
#include "z_reach_types.h"

void PrintIt(uint32 *C);
void PrintCast(uint32 *C);
void PrintCompared(uint32 *C);
void PrintAsId(uint32 *C);
void FormatIt(uint32 *C);
void PrintMoved(uint32 *C);
void PrintPercN(uint32 *C);
void PrintPercS(uint32 *C);
void PrintFmtVar(uint32 *C);
void PrintWidth(uint32 *C);
void PrintShadow(uint32 *C);
void PrintViaHelper(uint32 *C);
void PrintPositional(uint32 *C);
void PrintUnformatted(uint32 *C);
void PrintAfterM(uint32 *C);
void PrintAfterDouble(uint32 *C);
void PrintWithDouble(uint32 *C);
void PrintAfterQuad(uint32 *C);
void PrintWithLongDouble(uint32 *C);

static CFE_TBL_Handle_t H;

static void HandA(Wrap_t *W)
{
    char Buf[20];
    strncpy(Buf, W->Name, sizeof(Buf));
    CFE_TBL_Share(&H, Buf);
}
static void HandB(Wrap_t *W)
{
    char Buf[20];
    strncpy(Buf, W->Name, sizeof(Buf));
    CFE_TBL_Share(&H, Buf);
}
static const Wrap_t INIT[2] = {{"OWNER.A", HandA}, {"OWNER.B", HandB}};
App_t               AppData;

void Dispatch(Wrap_t *W)
{
    if (W->Fn)
    {
        W->Fn(W);
    }
}

void Setup(void)
{
    Wrap_t *W = AppData.Tbl;
    int     i;
#if VARIANT == 1
    PrintIt(&AppData.Count);
#elif VARIANT == 2
    PrintCast(&AppData.Count);
#elif VARIANT == 3
    PrintCompared(&AppData.Count);
#elif VARIANT == 4
    PrintAsId(&AppData.Count);
#elif VARIANT == 5
    FormatIt(&AppData.Count);
#elif VARIANT == 6
    PrintMoved(&AppData.Count);
#elif VARIANT == 7
    PrintPercN(&AppData.Count);
#elif VARIANT == 8
    PrintPercS(&AppData.Count);
#elif VARIANT == 9
    PrintFmtVar(&AppData.Count);
#elif VARIANT == 10
    PrintWidth(&AppData.Count);
#elif VARIANT == 11
    PrintShadow(&AppData.Count);
#elif VARIANT == 12
    PrintViaHelper(&AppData.Count);
#elif VARIANT == 13
    PrintPositional(&AppData.Count);
#elif VARIANT == 14
    PrintUnformatted(&AppData.Count);
#elif VARIANT == 15
    PrintAfterM(&AppData.Count);
#elif VARIANT == 16
    PrintAfterDouble(&AppData.Count);
#elif VARIANT == 17
    PrintWithDouble(&AppData.Count);
#elif VARIANT == 18
    PrintAfterQuad(&AppData.Count);
#elif VARIANT == 19
    PrintWithLongDouble(&AppData.Count);
#endif
    for (i = 0; i < 2; ++i)
    {
        *W = INIT[i];
        Dispatch(W);
        ++W;
    }
}
