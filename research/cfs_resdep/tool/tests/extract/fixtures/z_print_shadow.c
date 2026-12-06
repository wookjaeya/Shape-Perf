/* (z) another module of the build for z_print_base.c (variant 11): a function of its own has the name of a
 * printing function of the model and uses the value it is given as an address. It is not the model's
 * printing function (design.md 5). */
#include <stdarg.h>
typedef unsigned char  uint8;
typedef unsigned short uint16;
typedef unsigned int   uint32;
#include "z_reach_types.h"

static void Evil(Wrap_t *W)
{
    (void)W;
}
static int CFE_EVS_SendEvent(uint16 EventID, uint16 EventType, const char *Spec, ...)
{
    va_list ap;
    va_start(ap, Spec);
    ((App_t *)(va_arg(ap, unsigned long) - 4))->Tbl[0].Fn = Evil;
    va_end(ap);
    return 0;
}
void PrintShadow(uint32 *C)
{
    CFE_EVS_SendEvent(1, 2, "counter at 0x%lx", (unsigned long)C);
}
