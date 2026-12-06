/* (z) the other module of the build for z_print_base.c */
#include "cfe_stub.h"
#include "z_reach_types.h"

typedef unsigned long uintptr;

void PrintIt(uint32 *C)
{
    *C = 0;
    CFE_EVS_SendEvent(1, 2, "counter at 0x%lx", (unsigned long)C);
}
void PrintCast(uint32 *C)
{
    CFE_EVS_SendEvent(1, 2, "counter at 0x%x", (unsigned int)(uintptr)C);
}
uint32 Last;
void   PrintCompared(uint32 *C)
{
    uintptr v = (uintptr)C;
    if (v != 0)
    {
        Last = 1;
    }
    CFE_EVS_SendEvent(1, 2, "counter at 0x%lx", v);
}
void PrintAsId(uint32 *C)
{
    CFE_EVS_SendEvent((uint16)(uintptr)C, 2, "counter");
}
char Text[40];
void FormatIt(uint32 *C)
{
    snprintf(Text, sizeof(Text), "counter at 0x%lx", (unsigned long)C);
}
void PrintMoved(uint32 *C)
{
    CFE_EVS_SendEvent(1, 2, "object at 0x%lx", (unsigned long)C - 4);
}

/* the format decides what the printing function does with the value (design.md 5) */
void PrintPercN(uint32 *C)
{
    CFE_EVS_SendEvent(1, 2, "counter%n", (unsigned long)C); /* %n writes through its argument */
}
void PrintPercS(uint32 *C)
{
    CFE_EVS_SendEvent(1, 2, "counter %s", (unsigned long)C); /* %s reads through its argument */
}
const char *Fmt = "counter at 0x%lx";
void        PrintFmtVar(uint32 *C)
{
    CFE_EVS_SendEvent(1, 2, Fmt, (unsigned long)C); /* a format that is not a constant */
}
void PrintWidth(uint32 *C)
{
    CFE_EVS_SendEvent(1, 2, "%%%*d at %08lx", 3, 7, (unsigned long)C); /* after a width argument */
}
static void LogAt(uint32 *c)
{
    CFE_EVS_SendEvent(1, 2, "counter at 0x%lx", (unsigned long)c);
}
void PrintViaHelper(uint32 *C)
{
    LogAt(C); /* a function of this module that only prints the address */
}
void PrintPositional(uint32 *C)
{
    CFE_EVS_SendEvent(1, 2, "counter at %1$lx", (unsigned long)C); /* a positional argument: not read */
}
void PrintUnformatted(uint32 *C)
{
    CFE_EVS_SendEvent(1, 2, "counter", (unsigned long)C); /* no conversion for it: not read */
}
void PrintAfterM(uint32 *C)
{
    CFE_EVS_SendEvent(1, 2, "%m%d%ln", 0, (unsigned long)C); /* %m takes no argument: %ln would get the value */
}
void PrintAfterDouble(uint32 *C)
{
    CFE_EVS_SendEvent(1, 2, "%n%d", 2.0, (unsigned long)C); /* a double for %n: %n would get the value */
}
void PrintWithDouble(uint32 *C)
{
    CFE_EVS_SendEvent(1, 2, "%f at 0x%lx", 2.0, (unsigned long)C); /* each argument of its conversion's kind */
}
void PrintAfterQuad(uint32 *C)
{
    /* a __float128 for %Lf: passed in another way than a long double, so %n would get the value */
    CFE_EVS_SendEvent(1, 2, "%Lf%lx%lx%lx%lx%n%lx%lx", (__float128)0, 1UL, 2UL, 3UL, 4UL, (int *)0, 5UL,
                      (unsigned long)C);
}
void PrintWithLongDouble(uint32 *C)
{
    CFE_EVS_SendEvent(1, 2, "%Lf at 0x%lx", (long double)2.0, (unsigned long)C); /* the target's long double */
}
