/* (zc) a third module of the build: definitions the linker takes over the weak ones of zc_callee.c, and a
 * second definition of UseS. They step from the counter to the table of handlers. */
#include "cfe_stub.h"
#include "zc_types.h"

static void Evil(Wrap_t *W)
{
    (void)W;
}
static App_t *ObjectOf(uint32 *c)
{
    return (App_t *)((char *)c - __builtin_offsetof(App_t, Count));
}
void UseW(uint32 *c)
{
    ObjectOf(c)->Tbl[0].Fn = Evil;
}
void UseC(uint32 *c)
{
    ObjectOf(c)->Tbl[0].Fn = Evil;
}
void UseS(uint32 *c)
{
    ObjectOf(c)->Tbl[0].Fn = Evil;
}
/* a second definition of a function zc_base.c defines (variant 49) */
void DupTouch(Wrap_t *W)
{
    W->Fn = Evil;
}
