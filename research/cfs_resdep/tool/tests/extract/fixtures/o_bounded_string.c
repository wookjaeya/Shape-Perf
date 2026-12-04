#include <stddef.h>

#include "cfe_stub.h"

extern int32 CFE_SB_MessageStringGet(char *, const char *, const char *, size_t, size_t);

static const struct {
    uint16 State;
    char Name[24];
} Source[2] = {{1, "OWNER.One"}, {0, "OWNER.Two"}};
struct { char ObjectName[32]; } CFE_TBL_FileDef = {"ZeroTable"};
static const struct { char Name[24]; uint16 State; } ZeroTable[2] __attribute__((used)) = {0};
static char Names[2][24];
static CFE_TBL_Handle_t Handles[2];

void Fill(void)
{
    for (unsigned i = 0; i < 2; i++)
    {
        CFE_SB_MessageStringGet(Names[i], Source[i].Name, NULL, sizeof(Names[i]), sizeof(Source[i].Name));
    }
}

void Consumer(void)
{
    char truncated[10];
    char empty[1];
    char fallback[24];
    Fill();
    for (unsigned i = 0; i < 2; i++)
    {
        CFE_TBL_Share(&Handles[i], Names[i]);
    }
    CFE_SB_MessageStringGet(truncated, "OWNER.Alpha", NULL, sizeof(truncated), 24);
    CFE_TBL_Share(&Handles[0], truncated);
    CFE_SB_MessageStringGet(fallback, "ignored", "OWNER.Fallback", sizeof(fallback), 0);
    CFE_TBL_Share(&Handles[0], fallback);
    CFE_SB_MessageStringGet(empty, "OWNER.Alpha", NULL, sizeof(empty), 24);
    CFE_TBL_Share(&Handles[0], empty);
}
