import React, { useEffect, useState } from 'react'
import { Layout, Button, Typography, Drawer, Menu } from 'antd'
import { MenuOutlined } from '@ant-design/icons'
import { navigate } from '../../api/publicApi'

const { Header, Content, Footer } = Layout
const { Text } = Typography

// Shared brand palette for the public B2B showcase.
// Primary brand color is a deep slate blue (outdoor/reliable/professional);
// pairs with the warm orange accent for a complementary blue-orange scheme.
export const COLORS = {
  forest: '#2F3E4E',
  orange: '#E8743B',
  charcoal: '#2B2B2B',
  white: '#FAFAF7',
}

interface NavItem {
  label: string
  path: string
}

const NAV_ITEMS: NavItem[] = [
  { label: 'Home', path: '/' },
  { label: 'Products', path: '/products' },
  { label: 'About', path: '/about' },
  { label: 'Cooperation', path: '/cooperation' },
]

function isNavActive(itemPath: string, currentPath: string): boolean {
  if (itemPath === '/') return currentPath === '/'
  return currentPath === itemPath || currentPath.startsWith(itemPath + '/')
}

// Breakpoint per acceptance spec: mobile <=768px, desktop >=769px.
const MOBILE_QUERY = '(max-width: 768px)'

function useIsMobile(): boolean {
  const [isMobile, setIsMobile] = useState<boolean>(
    () => typeof window !== 'undefined' && window.matchMedia(MOBILE_QUERY).matches,
  )
  useEffect(() => {
    const mql = window.matchMedia(MOBILE_QUERY)
    const onChange = (e: MediaQueryListEvent) => setIsMobile(e.matches)
    // Safari <14 needs addListener; modern browsers use addEventListener.
    if (mql.addEventListener) {
      mql.addEventListener('change', onChange)
      return () => mql.removeEventListener('change', onChange)
    }
    mql.addListener(onChange)
    return () => mql.removeListener(onChange)
  }, [])
  return isMobile
}

export default function PublicLayout({
  children,
  currentPath,
}: {
  children: React.ReactNode
  currentPath: string
}) {
  const isMobile = useIsMobile()
  const [drawerOpen, setDrawerOpen] = useState(false)

  // Close the drawer whenever the active route changes (navigation completes).
  useEffect(() => {
    setDrawerOpen(false)
  }, [currentPath])

  const go = (path: string) => {
    setDrawerOpen(false)
    navigate(path)
  }

  const desktopNav = (
    <div style={{ display: 'flex', alignItems: 'center', gap: 28 }}>
      <nav style={{ display: 'flex', alignItems: 'center', gap: 24 }}>
        {NAV_ITEMS.map((item) => {
          const active = isNavActive(item.path, currentPath)
          return (
            <span
              key={item.path}
              onClick={() => navigate(item.path)}
              style={{
                cursor: 'pointer',
                fontSize: 15,
                fontWeight: active ? 600 : 400,
                color: active ? COLORS.forest : COLORS.charcoal,
                borderBottom: active ? `2px solid ${COLORS.orange}` : '2px solid transparent',
                paddingBottom: 4,
              }}
            >
              {item.label}
            </span>
          )
        })}
      </nav>

      <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
        <Button
          type="primary"
          onClick={() => navigate('/request-a-quote')}
          style={{ background: COLORS.forest, borderColor: COLORS.forest, fontWeight: 600 }}
        >
          Request a Quote
        </Button>
        <span
          onClick={() => navigate('/login')}
          style={{ cursor: 'pointer', fontSize: 14, color: COLORS.charcoal }}
        >
          Partner Login
        </span>
      </div>
    </div>
  )

  const mobileNav = (
    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
      <Button
        type="primary"
        onClick={() => navigate('/request-a-quote')}
        style={{
          background: COLORS.forest,
          borderColor: COLORS.forest,
          fontWeight: 600,
          padding: '0 8px',
          whiteSpace: 'nowrap',
        }}
      >
        Request a Quote
      </Button>
      <Button
        aria-label={drawerOpen ? 'Close navigation menu' : 'Open navigation menu'}
        aria-expanded={drawerOpen}
        aria-haspopup="true"
        icon={<MenuOutlined />}
        onClick={() => setDrawerOpen(true)}
        style={{ borderColor: COLORS.charcoal, color: COLORS.charcoal }}
      />
    </div>
  )

  return (
    <Layout style={{ minHeight: '100vh', background: COLORS.white }}>
      <Header
        style={{
          background: COLORS.white,
          borderBottom: '1px solid #E0E0DA',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: isMobile ? '0 8px' : '0 32px',
          height: 64,
          lineHeight: 'normal',
          gap: 8,
        }}
      >
        <div
          onClick={() => navigate('/')}
          style={{
            cursor: 'pointer',
            color: COLORS.forest,
            fontSize: isMobile ? 17 : 20,
            fontWeight: 700,
            letterSpacing: 0.2,
            whiteSpace: 'nowrap',
          }}
        >
          Nuotao Outdoor
        </div>

        {isMobile ? mobileNav : desktopNav}
      </Header>

      <Drawer
        placement="right"
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        title="Navigation"
        // ESC-to-close is provided natively by antd Drawer (keyboard dismissible).
      >
        <Menu
          mode="vertical"
          selectedKeys={[currentPath]}
          items={[
            ...NAV_ITEMS.map((item) => ({
              key: item.path,
              label: item.label,
            })),
            { type: 'divider' as const },
            { key: '/login', label: 'Partner Login' },
            { key: '/request-a-quote', label: 'Request a Quote' },
          ]}
          onClick={({ key }) => go(key)}
          style={{ borderInlineEnd: 'none' }}
        />
      </Drawer>

      <Content style={{ background: COLORS.white }}>{children}</Content>

      <Footer
        style={{
          background: COLORS.charcoal,
          color: '#EDEDE6',
          padding: '40px 32px 24px',
        }}
      >
        <div
          style={{
            maxWidth: 1200,
            margin: '0 auto',
            display: 'flex',
            flexWrap: 'wrap',
            justifyContent: 'space-between',
            gap: 32,
          }}
        >
          <div style={{ maxWidth: 360 }}>
            <div style={{ fontSize: 18, fontWeight: 700, marginBottom: 8, color: '#FFFFFF' }}>
              Nuotao Outdoor
            </div>
            <Text style={{ color: '#C9C9C1', fontSize: 14 }}>
              Practical camping and hiking products for retail and wholesale buyers.
            </Text>
          </div>

          <div>
            <div style={{ fontSize: 14, fontWeight: 600, marginBottom: 12, color: '#FFFFFF' }}>
              Links
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <span
                onClick={() => navigate('/apply')}
                style={{ cursor: 'pointer', fontSize: 14, color: '#C9C9C1' }}
              >
                Wholesale / B2B
              </span>
              <span
                onClick={() => navigate('/login')}
                style={{ cursor: 'pointer', fontSize: 14, color: '#C9C9C1' }}
              >
                Already a partner? Log in
              </span>
              <span
                onClick={() => navigate('/request-a-quote')}
                style={{ cursor: 'pointer', fontSize: 14, color: '#C9C9C1' }}
              >
                Request a Quote
              </span>
            </div>
          </div>
        </div>

        <div
          style={{
            maxWidth: 1200,
            margin: '24px auto 0',
            borderTop: '1px solid #44443F',
            paddingTop: 16,
          }}
        >
          <Text style={{ color: '#9C9C94', fontSize: 13 }}>© 2026 Nuotao Outdoor</Text>
        </div>
      </Footer>
    </Layout>
  )
}
