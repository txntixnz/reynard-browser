//
//  GeckoView.h
//  Reynard
//
//  Created by Minh Ton on 1/2/26.
//

#ifndef GeckoView_h
#define GeckoView_h

#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>

FOUNDATION_EXPORT double GeckoViewVersionNumber;
FOUNDATION_EXPORT const unsigned char GeckoViewVersionString[];

#import "ExtensionBridge.h"
#import "GeckoRuntimeBridge.h"
#import "TSUtils.h"
#import "WebRequestErrorBridge.h"
#import <GeckoView/GeckoViewSwiftSupport.h>
#import <GeckoView/IOSBootstrap.h>

// Install once per Gecko child view, including when a tab is reattached.
FOUNDATION_EXPORT void GeckoInstallEmptyFieldPaste(UIView * _Nonnull view);

#endif /* GeckoView_h */
