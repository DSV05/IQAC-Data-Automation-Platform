import { useAuthStore } from "@/store/auth.store";
import type { UserRole } from "@/types";
import { hasMinimumRole } from "@/utils/roles";

export function useMinimumRole(minimum: UserRole) {
  return useAuthStore(({ user }) => !!user && hasMinimumRole(user.role, minimum));
}
