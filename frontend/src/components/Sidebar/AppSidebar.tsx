import {
  Briefcase,
  ClipboardList,
  Coins,
  Film,
  FolderKanban,
  History,
  Home,
  Images,
  MessageSquareText,
  ReceiptText,
  ShieldCheck,
  SlidersHorizontal,
  Smartphone,
  Users,
  WandSparkles,
} from "lucide-react"

import { SidebarAppearance } from "@/components/Common/Appearance"
import { Logo } from "@/components/Common/Logo"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
} from "@/components/ui/sidebar"
import useAuth from "@/hooks/useAuth"
import { type Item, Main } from "./Main"
import { User } from "./User"

const baseItems: Item[] = [
  { icon: Home, title: "Dashboard", path: "/" },
  { icon: Briefcase, title: "Items", path: "/items" },
]

export function AppSidebar() {
  const { user: currentUser } = useAuth()

  const items = currentUser?.is_superuser
    ? [
        ...baseItems,
        { icon: Users, title: "Admin", path: "/admin" },
        { icon: Smartphone, title: "App Users", path: "/app-users" },
        {
          icon: ClipboardList,
          title: "Account Deletion",
          path: "/account-deletion",
        },
        {
          icon: FolderKanban,
          title: "Effect Categories",
          path: "/effect-categories",
        },
        { icon: Images, title: "Effects", path: "/effects" },
        { icon: Coins, title: "Coin Wallet", path: "/coin-wallet" },
        { icon: Film, title: "Video Tasks", path: "/video-tasks" },
        { icon: ShieldCheck, title: "Upload Reviews", path: "/upload-reviews" },
        {
          icon: MessageSquareText,
          title: "App Contents",
          path: "/app-contents",
        },
        {
          icon: WandSparkles,
          title: "App Generations",
          path: "/app-generations",
        },
        { icon: ReceiptText, title: "App Orders", path: "/app-orders" },
        {
          icon: SlidersHorizontal,
          title: "App Configs",
          path: "/app-configs",
        },
        { icon: History, title: "App Logs", path: "/app-operation-logs" },
      ]
    : baseItems

  return (
    <Sidebar collapsible="icon">
      <SidebarHeader className="px-4 py-6 group-data-[collapsible=icon]:px-0 group-data-[collapsible=icon]:items-center">
        <Logo variant="responsive" />
      </SidebarHeader>
      <SidebarContent>
        <Main items={items} />
      </SidebarContent>
      <SidebarFooter>
        <SidebarAppearance />
        <User user={currentUser} />
      </SidebarFooter>
    </Sidebar>
  )
}

export default AppSidebar
