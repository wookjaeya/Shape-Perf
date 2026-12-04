#include <stdint.h>

typedef struct {
    uint32_t Id;
    char Name[20];
    uint32_t Flags;
} Peer;

typedef struct {
    uint8_t Count;
    Peer Peers[16];
    uint16_t Tail;
} Table;

const Table PeerConfig = {2, {{1, "First", 4}, {2, "Second", 8}}, 123};
struct { char ObjectName[32]; } CFE_TBL_FileDef = {"PeerConfig"};
