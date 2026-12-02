/* (g) a table name built in a buffer. */
#include "cfe_stub.h"

static struct
{
    char             Name[32];
    CFE_TBL_Handle_t Handle;
} G;

static CFE_Status_t Attach(const char *app, const char *tbl)
{
    char             buf[64];
    CFE_TBL_Handle_t h;

    snprintf(buf, sizeof buf, "%s.%s", app, tbl);
    return CFE_TBL_Share(&h, buf);
}

CFE_Status_t Init(void)
{
    return Attach("APP_A", "Config");
}

/* May also be called from outside this file: the parameters stay open. */
CFE_Status_t AttachShared(const char *app, const char *tbl)
{
    char             buf[64];
    CFE_TBL_Handle_t h;

    snprintf(buf, sizeof buf, "%s.%s", app, tbl);
    return CFE_TBL_Share(&h, buf);
}

CFE_Status_t InitCopy(void)
{
    strncpy(G.Name, "APP_A.Limits", sizeof(G.Name));
    return CFE_TBL_Share(&G.Handle, G.Name);
}
